import requests
import logging
import sys
from config import Config
from typing import Dict, Any
import re
from openai_client import OpenAIClient
import time

class GarantAPI:
    def __init__(self):
        self.token = Config.GARANT_API_TOKEN
        self.base_url = "https://api.garant.ru/v1"
        self.openai_client = OpenAIClient()
        self.setup_logging()

    def setup_logging(self):
        """Настройка логирования без дублирования"""
        self.logger = logging.getLogger('garant_api')
        
        # Если логгер уже настроен, не добавляем обработчики
        if self.logger.hasHandlers():
            return
            
        self.logger.setLevel(logging.INFO)
        
        # Добавляем вывод в консоль
        console_handler = logging.StreamHandler(sys.stdout)
        console_handler.setFormatter(logging.Formatter(Config.LOG_FORMAT))
        self.logger.addHandler(console_handler)
        
        # Добавляем вывод в файл
        file_handler = logging.FileHandler(Config.LOG_FILE)
        file_handler.setFormatter(logging.Formatter(Config.LOG_FORMAT))
        self.logger.addHandler(file_handler)
        
        # Отключаем передачу логов родительскому логгеру
        self.logger.propagate = False

    def search(self, query: str) -> Dict[str, Any]:
        """Выполняет поиск в базе данных Гарант и получает содержимое документов"""
        try:
            # Базовая обработка запроса
            self.logger.info(f"Базовая обработка запроса: {query}")
            
            # Поиск документов
            search_results = self._search_documents(query)
            if not search_results.get('documents'):
                return {'documents': [], 'total_count': 0}

            # Добавляем исходный запрос в результаты
            processed_results = {
                'documents': [],
                'total_count': len(search_results.get('documents', [])),
                'query': query
            }

            for doc in search_results.get('documents', []):
                try:
                    # Получаем содержимое документа
                    doc_content = self._get_document_content(doc.get('topic'), doc.get('name'))
                    
                    # Создаем документ даже если он заблокирован
                    processed_doc = {
                        'title': doc.get('name', ''),
                        'document_id': doc.get('topic', ''),
                        'url': f"https://internet.garant.ru{doc.get('url', '')}",
                        'section': '',
                        'subsection': '',
                        'relevant_text': doc_content if doc_content else 'Документ временно недоступен'
                    }
                    processed_results['documents'].append(processed_doc)
                    self.logger.info(f"Обработан документ: {processed_doc['title']}")
                    
                except Exception as e:
                    self.logger.error(f"Ошибка при получении содержимого документа {doc.get('topic')}: {str(e)}")
                    continue

            # Выводим итоговую сводку найденных документов в терминал
            self.logger.info("Найденные документы:")
            for i, doc in enumerate(processed_results['documents'], 1):
                title = doc.get('title', 'Без названия')
                doc_id = doc.get('document_id', '')
                url = doc.get('url', '')
                number = doc.get('number', '')
                
                self.logger.info(f"{i}. {title}")
                if number:
                    self.logger.info(f"Название: {title}")
                    self.logger.info(f"Номер: {number}")
                else:
                    self.logger.info(f"Название: {title}")
                self.logger.info(f"Ссылка: {url}")
            
            # Возвращаем результаты даже если все документы заблокированы
            return processed_results

        except Exception as e:
            self.logger.error(f"Ошибка при поиске: {str(e)}")
            return {'documents': [], 'total_count': 0, 'error': str(e)}

    def _preprocess_query(self, query: str) -> str:
        """
        Предобработка поискового запроса
        """
        try:
            # Базовая очистка
            query = query.lower().strip()
            query = ' '.join(query.split())
            
            # Пробуем получить улучшенный запрос через GPT только если запрос длинный
            if len(query.split()) > 3:
                try:
                    prompt = f"""Переформулируй поисковый запрос для поиска в правовой базе данных.
                    Используй только 2-3 ключевых слова через пробел.
                    Исходный запрос: "{query}"
                    Пример ответа для запроса "что положено при переработках": 
                    сверхурочная работа компенсация"""
                    
                    improved_query = self.openai_client.get_improved_query(prompt)
                    
                    if improved_query:
                        # Очищаем результат
                        improved_query = re.sub(r'[^\w\s]', ' ', improved_query)
                        improved_query = ' '.join(improved_query.split())
                        self.logger.info(f"Исходный запрос: {query}")
                        self.logger.info(f"Улучшенный запрос через GPT: {improved_query}")
                        return improved_query
                except Exception as e:
                    self.logger.warning(f"GPT недоступен: {str(e)}")
            
            # Базовая обработка запроса
            # Расширенный список стоп-слов
            stop_words = {
                'что', 'как', 'какие', 'где', 'когда', 'почему', 'зачем', 'кто', 'чем',
                'при', 'для', 'про', 'об', 'в', 'на', 'под', 'над', 'из', 'от', 'у',
                'и', 'или', 'да', 'нет', 'не', 'ли', 'бы', 'же', 'за', 'без', 'до',
                'по', 'со', 'через', 'около', 'можно', 'нужно', 'надо', 'если', 'то',
                'этот', 'эта', 'это', 'эти', 'тот', 'та', 'те', 'такой', 'такая',
                'такое', 'такие', 'свой', 'своя', 'свое', 'свои', 'наш', 'ваш',
                'который', 'которая', 'которое', 'которые', 'кто', 'что', 'чей',
                'где', 'когда', 'куда', 'откуда', 'как', 'какой', 'чей', 'чья',
                'чье', 'чьи'
            }
            
            # Удаляем знаки препинания и приводим к нижнему регистру
            query = re.sub(r'[^\w\s]', ' ', query)
            words = query.split()
            
            # Фильтруем стоп-слова и короткие слова
            filtered_words = [word for word in words if word not in stop_words and len(word) > 2]
            
            if not filtered_words:
                self.logger.info(f"Все слова оказались стоп-словами, возвращаем исходный запрос: {query}")
                return query
                
            # Оставляем только 3 самых длинных слова
            filtered_words.sort(key=len, reverse=True)
            processed_query = ' '.join(filtered_words[:3])
            
            self.logger.info(f"Базовая обработка запроса: {processed_query}")
            return processed_query
            
        except Exception as e:
            self.logger.error(f"Ошибка при обработке запроса: {str(e)}")
            return query

    def _make_safe_request(self, method: str, url: str, **kwargs) -> requests.Response:
        """Выполняет HTTP-запрос с повторными попытками при ошибках"""
        max_retries = 5
        retry_delay = 2
        
        # Устанавливаем большее значение timeout по умолчанию
        if 'timeout' not in kwargs:
            kwargs['timeout'] = 90
            
        # Добавляем параметры SSL
        if 'verify' not in kwargs:
            kwargs['verify'] = True
        
        for attempt in range(max_retries):
            try:
                response = requests.request(method, url, **kwargs)
                
                # Если получили ответ 423, логируем и возвращаем
                if response.status_code == 423:
                    self.logger.warning(
                        f"Ресурс временно заблокирован (код 423): {url}. "
                        "Возможные причины: превышен лимит запросов или проблемы с доступом."
                    )
                    return response
                    
                # Повторяем попытку при ошибках сервера
                if response.status_code >= 500:
                    if attempt < max_retries - 1:
                        self.logger.warning(
                            f"Получен код {response.status_code}, "
                            f"повторная попытка через {retry_delay} сек."
                        )
                        time.sleep(retry_delay)
                        retry_delay *= 2
                        continue
                        
                # Логируем успешный ответ
                if response.status_code == 200:
                    self.logger.info(f"Успешный запрос к {url}")
                    
                return response
                
            except requests.exceptions.SSLError as e:
                if attempt < max_retries - 1:
                    self.logger.warning(f"SSL ошибка: {str(e)}, повторная попытка через {retry_delay} сек.")
                    time.sleep(retry_delay)
                    retry_delay *= 2
                    continue
                raise
                
            except requests.exceptions.ConnectionError as e:
                if attempt < max_retries - 1:
                    self.logger.warning(f"Ошибка подключения: {str(e)}, повторная попытка через {retry_delay} сек.")
                    time.sleep(retry_delay)
                    retry_delay *= 2
                    continue
                raise
                
            except requests.exceptions.Timeout as e:
                if attempt < max_retries - 1:
                    self.logger.warning(f"Таймаут: {str(e)}, повторная попытка через {retry_delay} сек.")
                    time.sleep(retry_delay)
                    retry_delay *= 2
                    continue
                raise
                
        raise Exception(f"Превышено максимальное количество попыток ({max_retries})")

    def _search_documents(self, query: str) -> Dict[str, Any]:
        """Выполняет поиск документов через API Гарант"""
        headers = {
            'Authorization': f'Bearer {self.token}',
            'Content-Type': 'application/json',
            'Accept': 'application/json'
        }
        
        # Применяем предобработку через GPT-5
        processed_query = self._preprocess_query(query)
        
        # Формируем поисковый запрос
        search_query = {
            "text": processed_query,
            "count": 3,
            "isQuery": False,
            "kind": ["001"],
            "sort": 0,
            "sortOrder": 0
        }

        try:
            self.logger.info(f"Отправляем запрос: {search_query}")
            
            response = self._make_safe_request(
                'POST',
                f"{self.base_url}/search",
                headers=headers,
                json=search_query
            )
            
            self.logger.info(f"Успешный запрос к {self.base_url}/search")
            self.logger.info(f"Код ответа: {response.status_code}")
            self.logger.info(f"Заголовки ответа: {dict(response.headers)}")
            
            # Обработка кода 423
            if response.status_code == 423:
                self.logger.warning("Поиск временно заблокирован")
                return {
                    "documents": [],
                    "error": "Поиск временно недоступен. Пожалуйста, попробуйте позже."
                }
            
            if response.status_code != 200:
                self.logger.error(f"Ответ сервера: {response.text}")
                return {
                    "documents": [], 
                    "error": f"Ошибка сервера: {response.status_code}"
                }
            
            try:
                result = response.json()
            except Exception as e:
                self.logger.error(f"Ошибка при разборе JSON: {str(e)}")
                return {
                    "documents": [], 
                    "error": "Неверный формат ответа"
                }
            
            if not isinstance(result, dict):
                self.logger.error(f"Неожиданный формат ответа: {result}")
                return {
                    "documents": [], 
                    "error": "Неверный формат ответа"
                }
            
            if 'documents' in result:
                self.logger.info(f"Найдено документов: {len(result['documents'])}")
                return result
            else:
                self.logger.warning("В ответе отсутствует поле 'documents'")
                self.logger.info(f"Полный ответ сервера: {result}")
                return {
                    "documents": [], 
                    "error": "Документы не найдены"
                }

        except Exception as e:
            self.logger.error(f"Неожиданная ошибка: {str(e)}")
            return {
                "documents": [], 
                "error": str(e)
            }

    def _get_document_content(self, topic_id: str, doc_title: str = "") -> str:
        """
        Получает содержимое документа через API Гарант по официальной схеме:
        1. Поиск (уже выполнен)
        2. Получение вхождений (информация о документе)
        3. Экспорт блока (HTML содержимое)
        Args:
            topic_id: ID документа
            doc_title: Название документа для поиска при блокировке
        """
        if not topic_id:
            return ""
        
        headers = {
            'Authorization': f'Bearer {self.token}',
            'Accept': 'application/json',
            'Content-Type': 'application/json'
        }
        
        try:
            # Шаг 2: Получение вхождений - информация о документе
            response = self._make_safe_request(
                'GET',
                f"{self.base_url}/topic/{topic_id}",
                headers=headers
            )
            
            self.logger.info(f"Успешный запрос к https://api.garant.ru/v1/topic/{topic_id}")
            
            # Получаем метаданные документа
            doc_info = None
            if response.status_code == 200:
                doc_info = response.json()
                self.logger.info("topic meta OK")
            
            # Если получили код 423, документ заблокирован
            if response.status_code == 423:
                self.logger.warning(f"Ресурс временно заблокирован (код 423): https://api.garant.ru/v1/topic/{topic_id}/text. Возможные причины: превышен лимит запросов или проблемы с доступом.")
                return "Документ временно недоступен. Пожалуйста, попробуйте позже или воспользуйтесь прямой ссылкой."
            
            # Шаг 3: Экспорт блока - получение HTML содержимого
            if doc_info:
                # Получаем HTML содержимое документа
                content_response = self._make_safe_request(
                    'GET',
                    f"{self.base_url}/topic/{topic_id}/html",
                    headers=headers
                )
                
                if content_response.status_code == 200:
                    content_info = content_response.json()
                    if content_info.get('items'):
                        # Объединяем все страницы документа
                        html_content = ""
                        for item in content_info['items']:
                            if item.get('text'):
                                html_content += item['text'] + "\n"
                        
                        if html_content:
                            # Извлекаем текстовое содержимое из HTML
                            text_content = self._extract_text_from_html(html_content)
                            return text_content
                elif content_response.status_code == 423:
                    self.logger.warning(f"Ресурс временно заблокирован (код 423): https://api.garant.ru/v1/topic/{topic_id}/html. Возможные причины: превышен лимит запросов или проблемы с доступом.")
                
                # Если не удалось получить HTML, возвращаем метаданные
                content_parts = []
                if doc_info.get('annotation'):
                    content_parts.append(doc_info['annotation'])
                if doc_info.get('name'):
                    content_parts.append(f"Название: {doc_info['name']}")
                if doc_info.get('number'):
                    content_parts.append(f"Номер: {doc_info['number']}")
                
                return "\n".join(content_parts) if content_parts else ""
            
            return "Не удалось получить информацию о документе"
            
        except Exception as e:
            self.logger.error(f"Ошибка при получении документа {topic_id}: {str(e)}")
            return ""

    def _extract_text_from_html(self, html_content: str) -> str:
        """Извлекает текстовое содержимое из HTML"""
        try:
            # Простое извлечение текста без внешних библиотек
            import re
            
            # Удаляем HTML теги
            text = re.sub(r'<[^>]+>', '', html_content)
            
            # Убираем лишние пробелы и переносы
            text = re.sub(r'\s+', ' ', text)
            
            # Очищаем от служебных символов
            text = text.strip()
            
            # Ограничиваем длину текста
            if len(text) > 5000:
                text = text[:5000] + "..."
                
            return text
            
        except Exception as e:
            self.logger.error(f"Ошибка при извлечении текста из HTML: {str(e)}")
            return html_content[:1000] + "..." if len(html_content) > 1000 else html_content

    def improve_query(self, query: str) -> str:
        """Улучшает поисковый запрос"""
        prompt = f"""
        Исходный запрос: {query}
        
        Улучши запрос для поиска в правовой базе, сохраняя исходную тему.
        Не меняй тему запроса, только улучши формулировку.
        
        Например:
        Запрос: "что положено при свадьбе"
        Улучшенный: "льготы и выплаты при бракосочетании"
        
        Верни только улучшенный запрос без пояснений.
        """
        
        try:
            improved = self.openai_client.get_improved_query(prompt)
            return improved if improved else query
        except:
            return query

    def get_document(self, topic_id: int) -> dict:
        """Получает полное содержимое документа по его topic ID"""
        try:
            headers = {
                'Authorization': f'Bearer {self.token}',
                'Accept': 'application/json',
                'Content-Type': 'application/json'
            }
            
            # Сначала получаем метаданные документа
            url = f"{self.base_url}/topic/{topic_id}"
            response = self._make_safe_request(
                'GET',
                url,
                headers=headers
            )
            
            if response.status_code == 200:
                # Теперь получаем текст документа
                text_url = f"{self.base_url}/topic/{topic_id}/text"
                text_response = self._make_safe_request(
                    'GET',
                    text_url,
                    headers=headers
                )
                
                if text_response.status_code == 200:
                    content = text_response.json()
                    if 'text' in content:
                        return {'content': content['text']}
                    
                self.logger.warning(f"Не удалось получить текст документа {topic_id}")
                return None
                
            elif response.status_code == 423:
                self.logger.warning(f"Документ {topic_id} временно заблокирован")
                return None
            else:
                self.logger.error(f"Ошибка при получении документа {topic_id}: {response.status_code}")
                return None
            
        except Exception as e:
            self.logger.error(f"Ошибка при запросе документа {topic_id}: {str(e)}")
            return None 
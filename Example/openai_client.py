from openai import OpenAI, OpenAIError
import logging
from .config import Config
import sys
from typing import Dict, Any
import time
import httpx

class OpenAIClient:
    def __init__(self, api_key=None, assistant_id=None, model=None, system_prompt=None):
        """Инициализация клиента OpenAI"""
        self.api_key = api_key or Config.OPENAI_API_KEY
        self.assistant_id = assistant_id or Config.ASSISTANT_ID
        self.model = model or "gpt-5"
        self.system_prompt = system_prompt
        
        if Config.PROXY_URL:
            self.http_client = httpx.Client(
                transport=httpx.HTTPTransport(proxy=Config.PROXY_URL, verify=False),
                follow_redirects=True,
                timeout=60.0
            )
            self.client = OpenAI(api_key=self.api_key, http_client=self.http_client)
        else:
            self.client = OpenAI(api_key=self.api_key)
        
        self.logger = logging.getLogger('openai_client')
        self.setup_logging()

    def setup_logging(self):
        self.logger = logging.getLogger('openai_client')
        self.logger.setLevel(logging.INFO)
        console_handler = logging.StreamHandler(sys.stdout)
        console_handler.setFormatter(logging.Formatter(Config.LOG_FORMAT))
        self.logger.addHandler(console_handler)
        file_handler = logging.FileHandler(Config.LOG_FILE)
        file_handler.setFormatter(logging.Formatter(Config.LOG_FORMAT))
        self.logger.addHandler(file_handler)

    def get_response(self, context: str) -> str:
        """Получает ответ от GPT на основе контекста (резервный метод)."""
        try:
            system_prompt = """Вы - опытный юридический ассистент...""" # Сокращено для краткости
            kwargs = {
                "model": "gpt-5",
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": context}
                ],
                "max_completion_tokens": 2000,
            }
            response = self.client.chat.completions.create(**kwargs)
            return response.choices[0].message.content
        except Exception as e:
            self.logger.error(f"Ошибка при получении ответа от GPT: {str(e)}")
            return "Извините, произошла ошибка при обработке запроса."

    def get_assistant_response(self, query, thread_id):
        """Получение ответа от ассистента с использованием существующего треда."""
        try:
            self.client.beta.threads.messages.create(thread_id=thread_id, role="user", content=query)
            run = self.client.beta.threads.runs.create(thread_id=thread_id, assistant_id=self.assistant_id)
            while True:
                run_status = self.client.beta.threads.runs.retrieve(thread_id=thread_id, run_id=run.id)
                if run_status.status == 'completed':
                    break
                time.sleep(1)
            messages = self.client.beta.threads.messages.list(thread_id=thread_id)
            for message in messages:
                if message.role == "assistant":
                    return message.content[0].text.value
            return "Не удалось получить ответ от ассистента."
        except Exception as e:
            self.logger.error(f"Ошибка при получении ответа от ассистента: {str(e)}")
            return "Произошла ошибка при обработке запроса."

    def create_thread(self) -> str | None:
        """Создает новый тред и возвращает его идентификатор."""
        try:
            thread = self.client.beta.threads.create()
            return thread.id
        except Exception as e:
            self.logger.error(f"Ошибка при создании треда: {str(e)}")
            return None

    def get_prompt_response(self, user_text: str, max_tokens: int | None = 1000) -> str:
        """Получает ответ от OpenAI с использованием prompt_id."""
        try:
            # ID и версия промпта должны быть установлены в .env
            # OPENAI_ASSISTANT_ID -> pmpt_...
            # OPENAI_ASSISTANT_VERSION -> e.g. "5"
            prompt_id = self.assistant_id
            prompt_version = Config.OPENAI_ASSISTANT_VERSION

            if not prompt_id or not prompt_id.startswith("pmpt_"):
                self.logger.error("Неверный или не задан OPENAI_ASSISTANT_ID для работы с prompt.")
                return "Ошибка конфигурации ассистента."

            self.logger.info(f"Вызов OpenAI prompt: id={prompt_id}, version={prompt_version}")
            
            response = self.client.responses.create(
                prompt={
                    "id": prompt_id,
                    "version": prompt_version,
                    # Переменные должны быть частью объекта prompt
                    "variables": {
                        "user_input": user_text
                    }
                },
                max_tokens=max_tokens
            )
            
            # Ответ от этого API приходит в другом формате
            if response.choices and response.choices[0].message.content:
                return response.choices[0].message.content.strip()
            
            return ""
        except OpenAIError as e:
            # Более специфичная обработка ошибок OpenAI
            self.logger.error(f"Ошибка API OpenAI при работе с prompt: {e.status_code} - {e.response.text}")
            return "Ассистент временно недоступен из-за ошибки API."
        except Exception as e:
            self.logger.error(f"Непредвиденная ошибка при получении ответа от prompt: {str(e)}")
            return ""
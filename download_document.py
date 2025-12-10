import os
import re
import sys
import time
from dotenv import load_dotenv
from garant_client_sync import GarantAPISync

# --- Configuration ---
INPUT_FILE = "documents_to_download.txt"
OUTPUT_DIR = r"C:\Profsous_CHATOPENAI_DOWNLOAD\DownloadGarant"
DELAY_BETWEEN_REQUESTS_SEC = 2.0 # Пауза, чтобы не перегружать API
# --- End Configuration ---

def log_info(message):
    print(f"[INFO] {message}")

def log_error(message):
    print(f"[ERROR] {message}", file=sys.stderr)

def sanitize_filename(name: str) -> str:
    """Очищает имя файла от недопустимых символов."""
    name = re.sub(r'[\\/*?"<>|]', "", name)
    return name[:150]

def download_document(api: GarantAPISync, query: str):
    log_info(f"Поиск: '{query}'...")
    try:
        search_result = api.search(query, count=1)
        if not search_result or not search_result.get("documents"):
            log_error(f"Не найден документ для запроса: '{query}'")
            return

        doc = search_result["documents"][0]
        doc_id = doc.get("topic")
        doc_title = doc.get("name", query)

        if not doc_id:
            log_error(f"Не удалось получить ID для документа: '{doc_title}'")
            return

        log_info(f"  -> Найден: '{doc_title}' (ID: {doc_id}). Загрузка текста...")
        full_text = api.get_document_content(str(doc_id))

        if not full_text:
            log_error(f"  -> Не удалось загрузить текст для ID: {doc_id}")
            return

        filename = f"{sanitize_filename(doc_title)}.txt"
        output_path = os.path.join(OUTPUT_DIR, filename)

        with open(output_path, "w", encoding="utf-8") as f:
            f.write(full_text)
        log_info(f"  -> Успешно сохранено в '{filename}' ({len(full_text)} байт)")

    except Exception as e:
        log_error(f"Произошла ошибка при обработке '{query}': {e}")

def main():
    log_info("--- Начало пакетной загрузки документов ---")
    load_dotenv()

    garant_token = os.getenv("GARANT_API_TOKEN")
    if not garant_token:
        log_error("Критическая ошибка: GARANT_API_TOKEN не найден.")
        sys.exit(1)

    if not os.path.exists(INPUT_FILE):
        log_error(f"Критическая ошибка: Файл '{INPUT_FILE}' не найден.")
        sys.exit(1)

    with open(INPUT_FILE, "r", encoding="utf-8") as f:
        document_queries = [line.strip() for line in f if line.strip()]
    
    log_info(f"Найдено {len(document_queries)} документов для загрузки.")
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    
    api = GarantAPISync(token=garant_token)

    for i, query in enumerate(document_queries, 1):
        log_info(f"\n--- Обработка документа {i}/{len(document_queries)} ---")
        download_document(api, query)
        if i < len(document_queries):
            log_info(f"Пауза {DELAY_BETWEEN_REQUESTS_SEC} сек...")
            time.sleep(DELAY_BETWEEN_REQUESTS_SEC)
    
    log_info("\n--- Пакетная загрузка завершена! ---")

if __name__ == "__main__":
    main()

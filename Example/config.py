import os


class Config:
    # OpenAI
    OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "")
    ASSISTANT_ID = os.getenv("OPENAI_ASSISTANT_ID", "")
    OPENAI_ASSISTANT_VERSION = os.getenv("OPENAI_ASSISTANT_VERSION", "5")
    LOG_FILE = os.getenv("LOG_FILE", "legal_assistant.log")
    LOG_FORMAT = os.getenv("LOG_FORMAT", "%(asctime)s - %(name)s - %(levelname)s - %(message)s")

    # Telegram
    TELEGRAM_TOKEN = os.getenv("BOT_TOKEN", "")

    # Garant
    GARANT_API_TOKEN = os.getenv("GARANT_API_TOKEN", "")
    GARANT_ENABLED = True
    GARANT_REQUEST_TIMEOUT = int(os.getenv("GARANT_REQUEST_TIMEOUT", "30"))
    GARANT_MAX_DOCUMENTS = int(os.getenv("GARANT_MAX_DOCUMENTS", "3"))

    # Proxy (optional)
    PROXY_HOST = os.getenv("PROXY_HOST", "")
    PROXY_PORT = os.getenv("PROXY_PORT", "")
    PROXY_USER = os.getenv("PROXY_USER", "")
    PROXY_PASS = os.getenv("PROXY_PASS", "")
    if PROXY_HOST and PROXY_PORT and PROXY_USER and PROXY_PASS:
        PROXY_URL = f"http://{PROXY_USER}:{PROXY_PASS}@{PROXY_HOST}:{PROXY_PORT}"
    else:
        PROXY_URL = ""

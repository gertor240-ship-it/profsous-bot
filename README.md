## Профсоюзный ассистент — Telegram бот

Минимальный бот для общения с ассистентом через OpenAI Responses API.

### Требования
- Python 3.10+
- Токен Telegram бота (`BOT_TOKEN`)
- Ключ OpenAI (`OPENAI_API_KEY`)

### Установка (Windows PowerShell)
```powershell
cd C:\Profsous_CHATOPENAI
python -m venv .venv
. .venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### Конфигурация
Скопируйте `.env.example` в `.env` и заполните:
```env
BOT_TOKEN=8476005229:REPLACE_ME
OPENAI_API_KEY=sk-REPLACE_ME
OPENAI_ASSISTANT_ID=pmpt_68cb9dbf2f948194a1c1366d9f89edd5008a6973e0895fc0
OPENAI_MODEL=gpt-4o-mini
SYSTEM_PROMPT=Вы — дружелюбный ассистент профсоюза. Отвечайте кратко и по делу.
```

### Запуск
```powershell
python bot.py
```

### Примечания
- Если задан `OPENAI_ASSISTANT_ID`, используется сохранённый промпт через Responses API.
- Иначе используется `OPENAI_MODEL` + `SYSTEM_PROMPT`.
- Не публикуйте реальные токены в Git.

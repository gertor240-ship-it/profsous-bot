import re
from typing import Any, Dict

def _escape_markdown_v2(text: str) -> str:
    """Escapes characters for Telegram MarkdownV2."""
    # Chars to escape: _ * [ ] ( ) ~ ` > # + - = | { } . !
    escape_chars = r'_*[]()~`>#+-=|{}.!'
    return re.sub(f'([\\{re.escape(escape_chars)}])', r'\\\1', text)

def format_garant_response(data: Dict[str, Any]) -> str:
    """Formats the response from Garant API into a user-friendly string."""
    if not data or not data.get("documents"):
        return "Гарант: подходящих документов не найдено."

    parts = []
    for i, doc in enumerate(data["documents"], 1):
        title = _escape_markdown_v2((doc.get("title") or "Без названия").strip())
        raw_quote = (doc.get("relevant_text") or "").strip()

        # Use * for bold in MarkdownV2
        doc_parts = [f"*{i}\\. Название документа:* {title}"]

        is_placeholder = not raw_quote or \
                         "документ временно недоступен" in raw_quote.lower() or \
                         "не удалось получить информацию" in raw_quote.lower()

        if is_placeholder:
            quote = 'Нет данных'
        else:
            max_len = 3000 // len(data["documents"])
            if len(raw_quote) > max_len:
                quote = _escape_markdown_v2(raw_quote[:max_len] + "...")
            else:
                quote = _escape_markdown_v2(raw_quote)
        
        doc_parts.append(f"*Точная цитата:* {quote}")
        
        parts.append("\n".join(doc_parts))

    # Escape the separator
    return "\n\n\-\-\-\n\n".join(parts)

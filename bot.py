import asyncio
import logging
import os
import re
import time
from queue import Queue
from threading import Thread
from typing import Optional
from datetime import datetime

from dotenv import load_dotenv
from openai import OpenAI
from telegram import Update
from telegram.constants import ChatAction, ParseMode
from telegram.ext import Application, ApplicationBuilder, CommandHandler, ContextTypes, MessageHandler, filters
from telegram.request import HTTPXRequest

def _escape_markdown_v2(text: str) -> str:
    """Escapes characters for Telegram MarkdownV2."""
    # Chars to escape: _ * [ ] ( ) ~ ` > # + - = | { } . !
    escape_chars = r'_*[]()~`>#+-=|{}.!'
    return re.sub(f'([{re.escape(escape_chars)}])', r'\\\1', text)

# Load .env
load_dotenv()

# Import modules

# Logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger("profs-bot")

# Ensure logs dir exists for dialog logs
LOG_DIR = os.getenv("DIALOG_LOG_DIR", "logs")
os.makedirs(LOG_DIR, exist_ok=True)

# Simple in-memory dedup for processed messages
_RECENT_MSGS: dict[str, float] = {}
_DEDUP_TTL_SEC = 180.0
_MAX_DEDUP_SIZE = 5000

# Env
BOT_TOKEN = os.getenv("BOT_TOKEN")
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
SYSTEM_PROMPT = os.getenv("SYSTEM_PROMPT")
DEBUG_SOURCE = os.getenv("DEBUG_SOURCE", "false").lower() in {"1", "true", "yes"}

# Assistants Configuration - from .env
ASSISTANT_1_ID = os.getenv("ASSISTANT_1_ID", "pmpt_68cb9dbf2f948194a1c1366d9f89edd5008a6973e0895fc0")
ASSISTANT_1_VERSION = os.getenv("ASSISTANT_1_VERSION", "23")
ASSISTANT_1_NAME = os.getenv("ASSISTANT_1_NAME", "Ассистент 1")

ASSISTANT_2_ID = os.getenv("ASSISTANT_2_ID", "pmpt_6926b132523c8195b2d5ac9020df3d4d0415af87e4379ba8")
ASSISTANT_2_VERSION = os.getenv("ASSISTANT_2_VERSION", "5")
ASSISTANT_2_NAME = os.getenv("ASSISTANT_2_NAME", "Ассистент 2")

ASSISTANT_3_ID = os.getenv("ASSISTANT_3_ID", "pmpt_6927036b7c948197b9c9a6eb7318e1530aad04bb50bb5967")
ASSISTANT_3_VERSION = os.getenv("ASSISTANT_3_VERSION", "1")
ASSISTANT_3_NAME = os.getenv("ASSISTANT_3_NAME", "Ассистент 3")

ASSISTANTS_CONFIG = {
    "1": {"id": ASSISTANT_1_ID, "version": ASSISTANT_1_VERSION, "name": ASSISTANT_1_NAME},
    "2": {"id": ASSISTANT_2_ID, "version": ASSISTANT_2_VERSION, "name": ASSISTANT_2_NAME},
    "3": {"id": ASSISTANT_3_ID, "version": ASSISTANT_3_VERSION, "name": ASSISTANT_3_NAME},
}


# Active assistants from .env (e.g. "1,2,3" or "1")
ACTIVE_ASSISTANTS_STR = os.getenv("ACTIVE_ASSISTANTS", "1,2,3")
ACTIVE_ASSISTANTS = [s.strip() for s in ACTIVE_ASSISTANTS_STR.split(",") if s.strip() in ASSISTANTS_CONFIG]

# Speed-related config
OPENAI_MAX_TOKENS = int(os.getenv("OPENAI_MAX_TOKENS", "8192"))
STREAM_UPDATE_INTERVAL_SEC = float(os.getenv("STREAM_UPDATE_INTERVAL_SEC", "0.6"))

MIN_CHARS_PER_UPDATE = int(os.getenv("MIN_CHARS_PER_UPDATE", "48"))

if not BOT_TOKEN:
    raise RuntimeError("BOT_TOKEN is not set. Put it in .env or environment.")
if not OPENAI_API_KEY:
    raise RuntimeError("OPENAI_API_KEY is not set. Put it in .env or environment.")

# OpenAI client
client = OpenAI()


def _write_dialog_log(chat_id: int, user_id: int, username: Optional[str], role: str, text: str) -> None:
    try:
        ts = datetime.now().isoformat(timespec="seconds")
        uname = username or "-"
        line = f"[{ts}] chat={chat_id} user={user_id} (@{uname}) role={role}: {text}\n"
        path = os.path.join(LOG_DIR, f"chat_{chat_id}.log")
        with open(path, "a", encoding="utf-8") as f:
            f.write(line)
    except Exception:
        logger.exception("Failed writing dialog log")


# History storage: chat_id -> list of dict(role, text)
HISTORY: dict[int, list[dict]] = {}
MAX_HISTORY_DEPTH = 60  # 30 pairs of Q&A


async def call_openai_streaming(
    user_text: str, processing_cb, *, assistant_config: Optional[dict] = None, system_prompt: Optional[str] = None, history: list[dict] = None
) -> str:
    """Stream ответ из OpenAI и вызывать processing_cb(partial_text) по мере поступления токенов.
    Если используется сохранённый ассистент (prompt), стриминг недоступен — вернём полный ответ разом.
    Возвращает итоговый полный текст ответа.
    """
    q: Queue[str | None] = Queue()

    # Prepare messages from history + current user text
    messages_payload = []
    
    # Add history
    if history:
        for msg in history:
            # API requires 'output_text' for assistant messages and 'input_text' for user messages
            content_type = "output_text" if msg["role"] == "assistant" else "input_text"
            messages_payload.append({
                "role": msg["role"],
                "content": [{"type": content_type, "text": msg["text"]}]
            })
            
    messages_payload.append({
        "role": "user",
        "content": [{"type": "input_text", "text": user_text}]
    })

    def worker() -> None:
        try:
            input_message = {
                "role": "user",
                "content": [
                    {"type": "input_text", "text": user_text}
                ],
            }
            source_desc = ""

            # If assistant prompt is used → no streaming (API doesn't accept 'prompt' in stream())
            if assistant_config:
                assistant_id = assistant_config["id"]
                assistant_version = assistant_config["version"]
                source_desc = f"assistant:{assistant_id} v{assistant_version}"
                logger.info("OpenAI source used: %s", source_desc)
                try:
                    resp = client.responses.create(
                        prompt={"id": assistant_id, "version": assistant_version},
                        input=messages_payload,
                    )
                    text = resp.output_text or ""
                    if text:
                        q.put(text)
                except Exception:
                    logger.exception("Non-stream assistant request failed")
                finally:
                    q.put(None)
                return

            # Otherwise use direct model with streaming
            items = []
            prompt_to_use = system_prompt or SYSTEM_PROMPT
            if prompt_to_use:
                items.append({
                    "role": "system",
                    "content": [{"type": "input_text", "text": prompt_to_use}],
                })
            
            # Add conversation history + current message
            items.extend(messages_payload)
            
            source_desc = f"model:{OPENAI_MODEL}"
            logger.info("OpenAI source used: %s", source_desc)

            current_text = ""
            last_push = 0.0
            try:
                # gpt-4o-mini supports temperature, let's use it for better responses
                with client.responses.stream(model=OPENAI_MODEL, input=items, max_output_tokens=OPENAI_MAX_TOKENS, temperature=0.1) as stream:
                    for event in stream:
                        if event.type == "response.output_text.delta":
                            current_text += event.delta
                            now = time.time()
                            if (now - last_push) >= STREAM_UPDATE_INTERVAL_SEC and len(current_text) >= MIN_CHARS_PER_UPDATE:
                                q.put(current_text)
                                last_push = now
                        elif event.type == "response.error":
                            logger.error("OpenAI stream error: %s", getattr(event, "error", None))
                    try:
                        final = stream.get_final_response()
                        final_text = getattr(final, "output_text", None)
                        if final_text:
                            q.put(final_text)
                        elif current_text:
                            q.put(current_text)
                    except RuntimeError as e:
                        if "Didn't receive a `response.completed` event" in str(e):
                            logger.warning("Stream finished without a completion event. Using accumulated text.")
                            if current_text:
                                q.put(current_text) # Use what we have
                        else:
                            raise # Re-raise other runtime errors
            except Exception:
                logger.exception("Streaming failed")
                if current_text:
                    q.put(current_text)
            finally:
                q.put(None)
        except Exception:
            logger.exception("Worker crash")
            q.put(None)

    thread = Thread(target=worker, daemon=True)
    thread.start()

    final_text = ""
    while True:
        part = await asyncio.to_thread(q.get)
        if part is None: # End of stream
            break
        final_text = part # Keep track of the latest full text
        try:
            await processing_cb(part)
        except Exception as e:
            if "message is not modified" not in str(e).lower():
                pass # Ignore telegram errors

    # Return the very last text we got, which should be the most complete one.
    return final_text.strip()







async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    # Clear history on start
    chat_id = update.effective_chat.id
    if chat_id in HISTORY:
        del HISTORY[chat_id]
    await update.message.reply_text(
        "Здравствуйте! Я ассистент профсоюза. Напишите ваш вопрос.")


async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(
        """Доступные команды:
/start - начать диалог (сброс контекста)
/help - показать это сообщение"""
    )





def _is_duplicate(update: Update) -> bool:
    try:
        chat_id = update.effective_chat.id if update.effective_chat else None
        message_id = update.message.message_id if update.message else None
        if chat_id is None or message_id is None:
            return False
        key = f"{chat_id}:{message_id}"
        now = time.time()
        if len(_RECENT_MSGS) > _MAX_DEDUP_SIZE:
            cutoff = now - _DEDUP_TTL_SEC
            for k in list(_RECENT_MSGS.keys()):
                if _RECENT_MSGS[k] < cutoff:
                    del _RECENT_MSGS[k]
        last = _RECENT_MSGS.get(key)
        if last and (now - last) < _DEDUP_TTL_SEC:
            return True
        _RECENT_MSGS[key] = now
        return False
    except Exception:
        return False


async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not update.message.text:
        return

    if _is_duplicate(update):
        return

    user_text = update.message.text.strip()
    chat_id = update.effective_chat.id

    # Log user message
    _write_dialog_log(chat_id, update.effective_user.id, update.effective_user.username, "user", user_text)

    # Initialize history if needed
    if chat_id not in HISTORY:
        HISTORY[chat_id] = []
    
    # Get current history copy for this turn
    current_history = list(HISTORY[chat_id])

    await context.bot.send_chat_action(chat_id=chat_id, action=ChatAction.TYPING)
    processing_msg = await update.message.reply_text("Ответ обрабатывается, подождите пожалуйста.")

    # Mode 3: only Garant


    # Modes 1 & 2: use OpenAI
    
    # If no assistants are active, fallback to default model behavior (or just warn)
    if not ACTIVE_ASSISTANTS:
         # Fallback to simple model chat if no assistants selected? 
         # Or treat as "use default model without assistant prompt"?
         # For now, let's assume if list is empty, we do nothing or use default model.
         # Let's use default model as fallback if no assistants configured.
         assistants_to_use = [None] 
    else:
        assistants_to_use = ACTIVE_ASSISTANTS

    for i, assistant_key in enumerate(assistants_to_use):
        assistant_cfg = ASSISTANTS_CONFIG.get(assistant_key) if assistant_key else None
        assistant_name = assistant_cfg.get("name", f"Ассистент {assistant_key}") if assistant_cfg else "Модель"
        
        # Prepare a message for this assistant
        # If we have multiple assistants, we might want to indicate which one is answering, 
        # but the user didn't ask for explicit labels, just sequential answers.
        
        last_sent = ""
        async def on_partial(text: str) -> None:
            nonlocal last_sent
            if text and text != last_sent:
                try:
                    # NOTE: OpenAI responses may contain HTML
                    await processing_msg.edit_text(text[:4000], parse_mode=ParseMode.HTML if "<" in text else None)
                    last_sent = text
                except Exception as e:
                    if "message is not modified" in str(e).lower():
                        return

        # Send header and create processing message for this assistant
        is_first_reply = (i == 0)
        
        if is_first_reply:
            # For first assistant (Trade Union), send image header
            try:
                # Delete the "processing" message
                await processing_msg.delete()
            except Exception:
                pass
            
            # Send image header for Trade Union documents
            header_image_path = os.path.join(os.path.dirname(__file__), "union_header.jpg")
            try:
                with open(header_image_path, 'rb') as photo:
                    await context.bot.send_photo(chat_id=update.effective_chat.id, photo=photo)
            except Exception as e:
                logger.error(f"Failed to send union header image: {e}")
                # Fallback to text header if image fails
                await context.bot.send_message(chat_id=update.effective_chat.id, text=f"━━━━━━━━━━━━━━━━\n{assistant_name}\n━━━━━━━━━━━━━━━━")
            
            # Create new message for the actual response
            processing_msg = await context.bot.send_message(chat_id=update.effective_chat.id, text="...")
        elif assistant_key == "2":
            # For second assistant (Garant), send text header "ДОКУМЕНТЫ ГАРАНТ"
            await context.bot.send_message(chat_id=update.effective_chat.id, text="━━━━━━━━━━━━━━━━\nДОКУМЕНТЫ ГАРАНТ\n━━━━━━━━━━━━━━━━")
            processing_msg = await context.bot.send_message(chat_id=update.effective_chat.id, text="...")

        else:
            # For other assistants (Regional legislation), send text header
            # This happens AFTER the previous assistant's response is complete
            await context.bot.send_message(chat_id=update.effective_chat.id, text=f"━━━━━━━━━━━━━━━━\n{assistant_name}\n━━━━━━━━━━━━━━━━")
            processing_msg = await context.bot.send_message(chat_id=update.effective_chat.id, text="...")

        reply = await call_openai_streaming(user_text, on_partial, assistant_config=assistant_cfg, history=current_history)
        
        # Remove asterisks from reply
        if reply:
            reply = reply.replace('*', '')

        if not reply:
            reply = "К сожалению, не удалось получить ответ."
            try:
                if reply != last_sent:
                    await processing_msg.edit_text(reply)
            except Exception:
                await update.message.reply_text(reply)
            _write_dialog_log(update.effective_chat.id, update.effective_user.id, update.effective_user.username, f"assistant_{assistant_key}", reply)
            
            # Update history even on failure to keep sequence? Or skip?
            # Let's add it so next assistant knows previous one failed or said something.
            if i == 0:
                 current_history.append({"role": "user", "text": user_text})
            current_history.append({"role": "assistant", "text": reply})
            continue

        chunks = [reply[i:i+4000] for i in range(0, len(reply), 4000)]
        if chunks:
            first = chunks[0]
            if first != last_sent:
                try:
                    await processing_msg.edit_text(first, parse_mode=ParseMode.HTML if "<" in first else None)
                    last_sent = first
                except Exception as e:
                    if "message is not modified" not in str(e).lower():
                        await update.message.reply_text(first, parse_mode=ParseMode.HTML if "<" in first else None)
            for idx in range(1, len(chunks)):
                await update.message.reply_text(chunks[idx], parse_mode=ParseMode.HTML if "<" in chunks[idx] else None)
                if idx < len(chunks) - 1:
                    await asyncio.sleep(0.1)


        # Log full assistant reply
        _write_dialog_log(update.effective_chat.id, update.effective_user.id, update.effective_user.username, f"assistant_{assistant_key}", reply)
        
        # Update history for next assistant and for global storage
        if i == 0:
             current_history.append({"role": "user", "text": user_text})
        current_history.append({"role": "assistant", "text": reply})
        
        # Add a small delay before next assistant (if not the last one)
        # This gives user time to see the current response before next header appears
        if i < len(assistants_to_use) - 1:
            await asyncio.sleep(1.0)
            
    # After all assistants are done, update global HISTORY
    # Trim to MAX_HISTORY_DEPTH
    if len(current_history) > MAX_HISTORY_DEPTH:
        current_history = current_history[-MAX_HISTORY_DEPTH:]
    HISTORY[chat_id] = current_history





async def error_handler(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    logger.exception("Unhandled error: %s", context.error)


def main() -> None:
    request = HTTPXRequest(
        connect_timeout=30.0,
        read_timeout=60.0,
        write_timeout=60.0,
        pool_timeout=10.0,
    )

    application: Application = ApplicationBuilder().token(BOT_TOKEN).request(request).build()

    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("help", help_cmd))

    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text))

    application.add_error_handler(error_handler)

    logger.info("Bot is starting...")
    application.run_polling(close_loop=False, drop_pending_updates=True, poll_interval=0.5)


if __name__ == "__main__":
    main()

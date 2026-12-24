import os
import re
import logging
from dotenv import load_dotenv
from telegram import Update
from telegram.ext import Application, MessageHandler, filters, ContextTypes

load_dotenv()
TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN")
ALLOWED_CHAT_ID = int(os.getenv("ALLOWED_CHAT_ID"))

logging.basicConfig(format="%(asctime)s - %(name)s - %(levelname)s - %(message)s", level=logging.INFO)

ABA_PAY_PATTERN = re.compile(
    r"paid\s+by\s+(.+?)\s*\(\*\d+\)",
    re.IGNORECASE
)

async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    message = update.effective_message
    if not message or not message.text:
        return

    match = ABA_PAY_PATTERN.search(message.text)
    if match:
        payer_name = match.group(1).strip()
        reply_text = (
            f"សូមអរគុណច្រើន {payer_name} សម្រាប់ការទូទាត់ប្រាក់! "
            f"សូមជូនពរឱ្យ ជួបតែសំណាងល្អ សុខភាពល្អ និងជោគជ័យគ្រប់ភារកិច្ច"
        )
        await message.reply_text(reply_text, reply_to_message_id=message.message_id)

def main():
    app = Application.builder().token(TELEGRAM_TOKEN).build()

    # Only listen to messages from your specific group/chat
    app.add_handler(
        MessageHandler(
            filters.Chat(chat_id=ALLOWED_CHAT_ID) & filters.TEXT & ~filters.COMMAND,
            handle_message
        )
    )

    print(f"ABA Pay auto-reply bot is running for chat ID: {ALLOWED_CHAT_ID}...")
    app.run_polling()

if __name__ == "__main__":
    main()
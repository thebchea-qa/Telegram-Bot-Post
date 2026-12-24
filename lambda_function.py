import json
import os
import re
import urllib.request
# ALLOWED_CHAT_ID=-xxxxxxxxxxxxxx,-xxxxxxxxxxxxxx
# SECRET_TOKEN=my_aba_secret_2026
# TELEGRAM_TOKEN=xxxxxxxxxxxxxxxxxxxx

TELEGRAM_TOKEN = os.environ["TELEGRAM_TOKEN"]
ALLOWED_CHAT_IDS = {
    int(cid.strip())
    for cid in os.environ["ALLOWED_CHAT_ID"].split(",")
    if cid.strip()
}
SECRET_TOKEN = os.environ.get("SECRET_TOKEN", "")

# Optional: set to the ABA Pay bot's exact username (lowercase, no @)
# Leave empty "" if you want to skip the sender check
ALLOWED_SENDER_USERNAME = ""

ABA_PAY_PATTERN = re.compile(
    r"paid\s+by\s+(.+?)\s*\(\*\d+\)",
    re.IGNORECASE,
)

def send_telegram_reply(chat_id: int, message_id: int, text: str):
    url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
    payload = {
        "chat_id": chat_id,
        "text": text,
        "reply_to_message_id": message_id,
    }
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=10) as resp:
        return resp.read()

def lambda_handler(event, context):
    # Verify Telegram secret token header
    headers = {k.lower(): v for k, v in (event.get("headers") or {}).items()}
    if SECRET_TOKEN and headers.get("x-telegram-bot-api-secret-token") != SECRET_TOKEN:
        return {"statusCode": 403, "body": "Forbidden"}

    try:
        body = json.loads(event.get("body") or "{}")
    except json.JSONDecodeError:
        return {"statusCode": 200, "body": "Ignored invalid JSON"}

    message = body.get("message") or body.get("channel_post")
    if not message or "text" not in message:
        return {"statusCode": 200, "body": "No text message"}

    chat_id = message.get("chat", {}).get("id")
    if chat_id not in ALLOWED_CHAT_IDS:
        return {"statusCode": 200, "body": "Ignored chat"}

    if ALLOWED_SENDER_USERNAME:
        sender = (message.get("from", {}).get("username") or "").lower()
        if sender != ALLOWED_SENDER_USERNAME:
            return {"statusCode": 200, "body": "Ignored sender"}

    text = message["text"]
    match = ABA_PAY_PATTERN.search(text)
    if match:
        payer_name = match.group(1).strip()
        reply_text = (
            f"សូមអរគុណច្រើន {payer_name} សម្រាប់ការទូទាត់ប្រាក់! "
            f"សូមជូនពរឱ្យ ជួបតែសំណាងល្អ សុខភាពល្អ និងជោគជ័យគ្រប់ភារកិច្ច"
        )
        send_telegram_reply(chat_id, message["message_id"], reply_text)

    return {"statusCode": 200, "body": "OK"}
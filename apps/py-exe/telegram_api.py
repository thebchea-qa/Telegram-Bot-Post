"""Telegram Bot API requests. Never include the request URL in error messages."""
import http.client
import json
import mimetypes
import secrets
from urllib.parse import urlencode

UNKNOWN = "Delivery unknown. Check Telegram before rescheduling."


class TelegramError(Exception):
    pass


def multipart(fields, media):
    kind, name, data = media
    boundary = secrets.token_hex(24)
    parts = []
    for key, value in fields.items():
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"'
                     f'\r\n\r\n{value}\r\n'.encode())
    mime = mimetypes.guess_type(name)[0] or "application/octet-stream"
    parts.extend([f'--{boundary}\r\nContent-Disposition: form-data; name="{kind}"; '
                  f'filename="{name}"\r\nContent-Type: {mime}\r\n\r\n'.encode(),
                  data, f"\r\n--{boundary}--\r\n".encode()])
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


def call(token, method, media=None, **fields):
    body, content_type = (multipart(fields, media) if media else
                          (urlencode(fields), "application/x-www-form-urlencoded"))
    connection = http.client.HTTPSConnection("api.telegram.org", timeout=90 if media else 15)
    try:
        connection.request("POST", f"/bot{token}/{method}", body, {"Content-Type": content_type})
        response = connection.getresponse()
        result = json.loads(response.read())
        if response.status == 200 and result["ok"]:
            return result["result"]
        if 400 <= response.status < 500:
            raise TelegramError(str(result.get("description", "Rejected")).replace(token, "[token]"))
        raise OSError
    except (http.client.HTTPException, ValueError, KeyError, TypeError):
        raise OSError from None
    finally:
        connection.close()


def send(token, chat, message, media=None):
    try:
        if media:
            method = "sendPhoto" if media[0] == "photo" else "sendDocument"
            call(token, method, media, chat_id=chat, caption=message)
        else:
            call(token, "sendMessage", chat_id=chat, text=message)
        return "Sent"
    except TelegramError as exc:
        return f"Rejected: {exc}"
    except OSError:
        return UNKNOWN


def validate(token, bot_id, destination):
    chat = call(token, "getChat", chat_id=destination)
    kind = chat["type"]
    rights = {"text", "photo", "document"}
    if kind != "private":
        member = call(token, "getChatMember", chat_id=chat["id"], user_id=bot_id)
        role = member["status"]
        if kind == "channel":
            if role != "creator" and not (role == "administrator" and member.get("can_post_messages")):
                raise TelegramError("Grant the bot Post Messages in this channel.")
        elif role not in ("creator", "administrator"):
            if role not in ("member", "restricted") or (role == "restricted" and not member.get("is_member")):
                raise TelegramError("Bot is not a member.")
            permissions = member if role == "restricted" else chat.get("permissions", {})
            rights = {key for key, flag in (("text", "can_send_messages"), ("photo", "can_send_photos"),
                                            ("document", "can_send_documents")) if permissions.get(flag)}
            if not rights:
                raise TelegramError("Bot has no posting permissions.")
    title = chat.get("title") or " ".join(chat.get(k, "") for k in ("first_name", "last_name")).strip()
    return str(chat["id"]), title or str(chat["id"]), kind, rights


def discover(token, bot_id, saved):
    candidates = dict.fromkeys(saved)
    notes = []
    try:
        # Omitting offset leaves updates unconfirmed. Never remove an existing webhook.
        updates = call(token, "getUpdates", timeout=0, limit=100)
        for update in updates:
            for item in update.values():
                if isinstance(item, dict) and "chat" in item:
                    candidates[str(item["chat"]["id"])] = None
    except (TelegramError, OSError):
        notes.append("Recent updates unavailable. Use Add chat if a webhook or another bot app is active.")
    chats = []
    for chat_id in candidates:
        try:
            chats.append(validate(token, bot_id, chat_id))
        except TelegramError as exc:
            notes.append(f"{chat_id}: {exc}")
        except OSError:
            notes.append("Network error. Refresh to check remaining chats.")
            break
    return chats, notes

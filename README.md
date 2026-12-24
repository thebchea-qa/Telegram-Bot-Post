# Telegram Bot Post

Send text, a photo, or a document to multiple Telegram chats immediately. The web dashboard and
Windows app have separate credentials and history. The web dashboard calls Telegram through its API.

| App | Run locally from this repository | Where data lives |
| --- | --- | --- |
| [Web dashboard](apps/web/README.md) | Node.js 22+, npm and Python 3 with `requirements.txt` for the server | SQLite database on the server; passwords hashed with scrypt; bot tokens encrypted with AES-256-GCM; HTTP-only session cookie |
| [Windows desktop](apps/py-exe/README.md) | Windows and Python 3.10+ with Tk | Local SQLite database; token protected by Windows |

## Quick start

Run one of these blocks in PowerShell from the repository root.

**Web**

```powershell
cd apps/web
python -m pip install -r ../api/requirements.txt
npm ci
npm run dev
```

Open http://127.0.0.1:8080/. Only the first setup and dependency updates require `npm ci` or
`pip install`. On the first visit, create your account with a username and password. In **My bots**,
add a bot, set your default and connect. The **Message** panel supports reusable text templates for
each bot. See [web setup](apps/web/README.md) for details.

The web frontend (`apps/web`) and Python API (`apps/api`) build and deploy independently.
See [AWS deployment](deploy/aws/README.md) for the S3/CloudFront frontend and EC2 API.

**Windows**

```powershell
cd apps/py-exe
python -m pip install -r requirements.txt
python telegram_scheduler.py
```

Get a token from **@BotFather** and enter it in the app. For a channel, grant the bot **Post Messages**. For a private chat, the recipient must start the bot first. Use a test destination before sending to multiple chats.

## Where to make changes

| Concern | Web (`apps/web/`) | Desktop (`apps/py-exe/`) |
| --- | --- | --- |
| Startup and event handling | `src/app.ts` | `telegram_scheduler.py` |
| Composer and preview | `src/ui/composer.ts` | `composer.py` |
| Telegram requests and permissions | `src/telegram.ts` | `telegram_api.py` |
| Delivery and results | `src/delivery.ts`, `src/ui/history.ts` | `Sender.send_now`, `Sender.finish_send` |
| Local storage | `apps/api/serve.py`, `src/api.ts`, `src/storage.ts` | `storage.py`, `credentials.py` |
| Verification | `npm run build` | `test_sender.py` |

The desktop entry point and database keep their original names for compatibility. Neither app schedules posts. If a delivery is **Unknown**, check Telegram before resending.

## Verify changes

From the repository root after installing dependencies:

```powershell
npm --prefix apps/web run build
python -m py_compile apps/api/serve.py
python -m unittest discover -s apps/py-exe -v
```

The desktop tests use simulated Telegram responses and temporary databases. Never commit bot tokens, local `.env` files, database files, or generated builds.

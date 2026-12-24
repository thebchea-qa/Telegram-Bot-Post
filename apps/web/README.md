# Post Studio

Use Node.js 22+, npm and Python 3. From the repository root:

```powershell
cd apps/web
python -m pip install -r requirements.txt
npm ci
npm run dev
```

Open http://127.0.0.1:8080/ in a modern browser. The dev command compiles TypeScript and starts the
Python server. The server serves `public/`, stores data in SQLite and proxies Telegram API calls.
`.env` is outside the served directory.

## Accounts and login

1. On the first visit, create the account: choose a username (3–32 letters, numbers, dots, dashes or
   underscores) and a password of at least 8 characters. This first account can only be created while
   the database has no users.
2. Later visits use **Sign in** with that username and password. The session is kept in an HTTP-only,
   SameSite=Strict cookie for 30 days; **Lock dashboard** signs out and clears it.
3. **My bots → Change password** requires the current password, stores a new scrypt hash and signs out
   other sessions. There is no password recovery service.
4. To reset a forgotten password, stop the server and delete `apps/web/data/post-studio.db` (this
   deletes all accounts, bots, chats, templates and history), then create a new account.
5. Only the first account can be created from the UI. The database scopes all bots, chats,
   templates and history by user ID; add more accounts with a trusted admin script if needed.

## Dashboard bots

1. Click **Add Bot**, enter an optional name and paste a token from @BotFather. **Edit** changes the name
   or replaces the token. Leave the token blank to keep it. **Delete** removes the saved credential;
   the bot's saved chats, templates and history remain on the server. **Set default** preselects
   another bot on future sign-ins.
2. Select a **Sending bot** and click **Connect**. Check the verified Telegram username before sending.
   **Switch bot** returns to the list and clears the current workspace and selection.
3. Bot tokens are encrypted on the server with AES-256-GCM using the key from
   `POST_STUDIO_SECRET_KEY` or `apps/web/data/secret.key`. They are never sent back to the browser.
   Telegram requests (including file uploads) go through `/api/bots/<botId>/telegram/<method>`.

## Message templates

After connecting a bot, click **+ New template** in the Message panel. The editor starts with the
current message text. Give it a unique name and save. Select a template and click **Use** to load it
into the composer for review, **Edit template** to change the saved version or **Delete template** to
remove it. Using a template never sends it. Templates save text and links only, separately for each
Telegram bot ID. Attach files in the composer.

## Sending

1. Verify the selected bot username before sending.
2. Add your bot to the destination. Channels require **Post Messages** and private users must start the
   bot. Refresh checks up to 18 destinations from 100 pending updates and saved chats. If a webhook or
   another poller interferes, add a numeric chat ID or `@channel` manually.
3. Select up to 30 destinations. Search filters the list; hidden selections remain selected. Check the
   names in the confirmation dialog.
4. Write up to 4,096 characters or attach a JPEG/PNG (10 MB) or document (50 MB) with an optional
   caption (1,024 characters). **Send now** contacts each destination in sequence and uploads the file
   for each one. Keep the tab open until it finishes. Check Telegram before retrying an **Unknown**
   result. There are no automatic retries.
5. The latest 500 delivery records are shown per account and bot. **Remove** affects saved history
   only. Attachments are forwarded in memory and are not stored.

## Data and privacy

| Data | Location | Protection |
| --- | --- | --- |
| Accounts | SQLite `users` table (`apps/web/data/post-studio.db`) | Passwords hashed with scrypt (n=32768, r=8, p=1) |
| Sessions | SQLite `sessions` table | Random cookie token, only SHA-256 hash stored; HTTP-only SameSite=Strict cookie |
| Telegram tokens | SQLite `bots` table | AES-256-GCM ciphertext with random nonce and per-bot associated data |
| Chats, templates, history | SQLite tables scoped by `(user_id, bot_id)` | Server-side account isolation; not encrypted at rest |
| Encryption key | `data/secret.key` or `POST_STUDIO_SECRET_KEY` env | Gitignored; back it up separately from the database |

Set `POST_STUDIO_SECRET_KEY` (URL-safe base64 of 32 random bytes) to a stable secret before using the
database with encrypted tokens; without it the server generates `apps/web/data/secret.key` on first
run. If the key is lost, saved bot tokens cannot be decrypted and must be re-added. Back up both the
key and `data/post-studio.db` if you need recoverability.

Local development runs over loopback HTTP. For any non-loopback deployment, terminate HTTPS in a
reverse proxy (Caddy, nginx, etc.) and keep the server on loopback unless you have your own network
controls: `python serve.py --host 127.0.0.1 --port 8080`. The server checks the `Origin` header on
state-changing API requests and marks cookies `Secure` when `X-Forwarded-Proto: https` is present.
GitHub Pages and other static-only hosts cannot run the API; deploy the Python server with a
persistent disk for `data/`.

Remember that the bot token is still used by the server when calling Telegram; protect the server,
`.env`, `data/` and backups, and revoke leaked tokens through @BotFather.

## Configuration

Copy `.env.example` to `.env` if you want to override defaults:

- `POST_STUDIO_SECRET_KEY` — URL-safe base64 32-byte encryption key. Generate with
  `python -c "import os, base64; print(base64.urlsafe_b64encode(os.urandom(32)).decode())"`.
- `POST_STUDIO_DB` — optional SQLite file path (default `apps/web/data/post-studio.db`).

The `.env` file is read by `serve.py`; existing process environment variables take precedence.

## Development

Edit `src/` for TypeScript and `public/index.html` or `public/style.css` for layout. The root
`tsconfig.json` compiles `src/` into `public/js/`, which Git ignores.

Run commands from `apps/web`:

| Command | Purpose |
| --- | --- |
| `npm run build` | Type-check and generate browser modules |
| `npm run watch` | Recompile on changes in a second terminal; refresh the browser to load changes |
| `npm run format` | Format source, HTML and CSS |
| `python -m unittest test_server.py -v` | Test accounts, storage, encryption and Telegram proxy API |

`app.ts` connects the bot and wires together destinations, composer and history. `api.ts` is the
typed browser API client. `delivery.ts` validates all targets before contacting Telegram. Each request
starts with an **Unknown** record so closing the tab mid-send cannot create a false success.
`storage.ts` talks to the server storage API, and `serve.py` handles accounts, sessions, encrypted
tokens, SQLite storage and the Telegram proxy.

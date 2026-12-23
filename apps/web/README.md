# Post Studio

Use Node.js 22+, npm and Python 3. From the repository root:

```powershell
cd apps/web
npm ci
npm run dev
```

Open http://127.0.0.1:8080/ in a modern browser. The dev command compiles TypeScript and starts a local Python server. The server exposes only `public/` and a password verification endpoint; `.env` is outside the served directory.

## Dashboard login and bots

1. **Local:** Set `DASHBOARD_PASSWORD` in `apps/web/.env` and run `npm run dev`. Type its value into **Sign in**. If you already have saved bots on that address, use their existing password in `.env` so they can still be decrypted. The local setup does not prompt you to create a password.
2. **GitHub Pages:** Create and confirm a password of at least 6 characters on first use. Use **My bots → Change password** to re-encrypt your bot list with a new password. GitHub Pages does not read the local `.env`. **Lock dashboard** or refresh to exit either mode.
3. Click **Add Bot**, enter an optional name and paste a token from @BotFather. **Edit** changes the name or replaces the token. Leave the token blank to keep it. **Delete** removes the saved credential after confirmation; Telegram and the bot's local history, templates and chats are unchanged.
4. The first bot is the default. Use **Set default** to preselect another bot on future sign-ins. The choice is stored in the encrypted list. If you delete the default, the next bot becomes the default.
5. Select a **Sending bot** and click **Connect**. Check the verified Telegram username before sending. **Switch bot** returns to the list and clears the current workspace and selection.

For local use, you can also add `BOT_1_NAME` and `BOT_1_TOKEN` to `.env`, then use `BOT_2_NAME` and `BOT_2_TOKEN` for another bot. Sign out and back in to reload the list. Edit these entries in `.env`; the dashboard does not save them in browser storage. Each entry needs a distinct bot ID and a real token. If you already saved the same bot in the browser, the `.env` entry takes precedence.

Each browser profile and origin has separate settings. If you forget the password, clear site data and set up again. This also removes local chats, templates and delivery history. There is no password recovery service.

## Message templates

After connecting a bot, click **+ New template** in the Message panel. The editor starts with the current message text. Give it a unique name and save. Select a template and click **Use** to load it into the composer for review, **Edit template** to change the saved version or **Delete template** to remove it. Using a template never sends it. Templates save text and links only, separately for each Telegram bot ID. Attach files in the composer.

## Sending

1. Verify the selected bot username before sending.
2. Add your bot to the destination. Channels require **Post Messages** and private users must start the bot. Refresh checks up to 18 destinations from 100 pending updates and saved chats. If a webhook or another poller interferes, add a numeric chat ID or `@channel` manually.
3. Select up to 30 destinations. Search filters the list; hidden selections remain selected. Check the names in the confirmation dialog.
4. Write up to 4,096 characters or attach a JPEG/PNG (10 MB) or document (50 MB) with an optional caption (1,024 characters). **Send now** contacts each destination in sequence and uploads the file for each one. Keep the tab open until it finishes. Check Telegram before retrying an **Unknown** result. There are no automatic retries.
5. The latest 500 delivery records are shown. **Remove** affects local history only. Clearing site data erases all saved chats and history for this origin. Older server and desktop data are not imported.

## Privacy and hosting

Use a trusted browser and a dedicated HTTPS origin or local loopback address. The static page is public. Sign-in unlocks this browser's saved bot credentials; it cannot restrict access to the site itself. The app encrypts names and tokens with Web Crypto (AES-256-GCM, PBKDF2-SHA-256, 600,000 iterations) and stores the encrypted result in localStorage.

The unlocked tab holds credentials in memory. Only the selected token is sent to Telegram. Telegram requires it in the API URL, so browser developer tools, extensions and network logs may expose it. Never share request logs or commit tokens. Revoke leaked tokens through @BotFather.

IndexedDB stores unencrypted chat details, templates, messages, filenames and results per bot. It does not store attachment bytes. Other pages on the same origin and anyone with access to the browser profile may read this data. A GitHub Pages project path shares its origin with other projects under the same hostname.

For optional GitHub Pages hosting, select **GitHub Actions** as the Pages source, then manually run **Publish Post Studio** from the Actions tab. The workflow publishes only `apps/web/public`. Never publish the repository root or your local `.env`.

## Development

Edit `src/` for TypeScript and `public/index.html` or `public/style.css` for layout. The root `tsconfig.json` compiles `src/` into `public/js/`, which Git ignores. The Pages workflow builds before publishing. For other static hosts, upload `public/` after building.

Run commands from `apps/web`:

| Command | Purpose |
| --- | --- |
| `npm run build` | Type-check and generate browser modules |
| `npm run watch` | Recompile on changes in a second terminal; refresh the browser to load changes |
| `npm run format` | Format source, HTML and CSS |

`app.ts` connects the bot and wires together destinations, composer and history. `delivery.ts` validates all targets before contacting Telegram. Each request starts with an **Unknown** record so closing the tab mid-send cannot create a false success. `storage.ts` separates IndexedDB databases by verified bot ID.

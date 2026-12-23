# Post Studio

This folder is a standalone web project. The Windows scheduler has its own database. Its posts and token are not imported.

## Local demo

Use Node 22.19+ and Python 3. In this folder run `npm ci`, then `npm test`. Run these commands in two separate terminals:

```powershell
node test.mjs --preview
```
```powershell
python -m http.server 8080 --bind 127.0.0.1 --directory public
```

Open http://127.0.0.1:8080 and use `local-preview-only`. This mock uses an isolated database and simulated Telegram responses. Never use the demo password in production. Stop both commands with Ctrl+C before starting a live instance.

## Real bot on this computer

Edit `.env` in **web**, outside `public` (copy `.env.example` if missing). Set `BOT_TOKEN` from @BotFather and `ADMIN_PASSWORD` to a unique random password of 24+ characters. Keep `APP_ORIGIN=http://127.0.0.1:8080`. The `.env` file is ignored by Git. Never enter the bot token in the dashboard.

Run `npm run init:local`, `npm run dev`, and the Python static server above. Wrangler local development does not automatically run cron: use `http://127.0.0.1:8787/__scheduled` to test due jobs. This mode contacts the real bot.

## Production

1. Choose a dedicated GitHub Pages origin. Use **only this web folder** as the root of a separate repository on `main`. Do not publish the parent drive or Python folder. For a project page like `https://OWNER.github.io/REPO/`, the origin is `https://OWNER.github.io` without a path or trailing slash. Other sites on that origin share browser privileges; use a dedicated domain if you host untrusted content. The login page and JavaScript are public. The Worker authenticates every data operation.
2. In `web`, use `npx wrangler login` to authorize your Cloudflare account. Enable R2 (billing activation may be required), then run:

   ```powershell
   npx wrangler d1 create studio
   npx wrangler r2 bucket create studio-attachments
   ```

   Set `database_id` in `wrangler.jsonc` to the D1 UUID. Set `vars.APP_ORIGIN` to the chosen HTTPS Pages origin. Keep these public settings separate from secrets. Use one binding for `DB` and one for `FILES`.
3. Initialize and deploy. The API stays locked until both secrets exist. Supply each secret at the hidden prompt. Do not include secret values in commands, GitHub variables, the workflow, or source files.

   ```powershell
   npx wrangler d1 execute studio --remote --file=schema.sql
   npm run deploy
   npx wrangler secret put BOT_TOKEN
   npx wrangler secret put ADMIN_PASSWORD
   ```

4. In the GitHub repository, choose **Settings → Pages → Source → GitHub Actions**. Under **Settings → Secrets and variables → Actions → Variables**, create `API_URL` with the public HTTPS Worker origin (e.g. `https://telegram-post-studio.your-subdomain.workers.dev`). Run **Actions → Publish Post Studio → Run workflow**, or push to `main`. The workflow publishes only `public/`. Deploy Worker changes separately with `npm run deploy`.
5. Sign in with the admin password. The dashboard verifies the bot, checks posting permissions and lists recent and previously saved chats. For missing channels grant **Post Messages**, then enter the channel username or chat ID. Private recipients must start the bot. Use a dedicated bot; another poller or webhook can interfere with discovery. Telegram does not expose a complete chat directory.

## Operating limits

- One administrator. Sessions last up to eight hours, held in page memory; refresh requires sign-in. Sign out to revoke the current session. To revoke every session run `npx wrangler d1 execute studio --remote --command "DELETE FROM sessions"`. Login attempts are limited by IP.
- Schedules use your browser's local time and are stored as UTC timestamps. Cron runs every minute and processes up to eight deliveries per invocation. Immediate posts also trigger processing. Large batches, uploads and Telegram limits can delay delivery. Check Telegram before retrying an **Unknown** outcome. Only cancel posts still queued.
- Select up to 30 destinations per submission. Refresh checks up to 18 chats per pass. The dashboard shows up to 500 entries, prioritizing pending posts. Text supports 4,096 characters, captions 1,024. Attach one JPEG/PNG up to 10 MB or document up to 50 MB. Telegram enforces additional image restrictions. The mobile preview is approximate.
- D1 stores chat metadata and messages until removed. R2 stays private; scheduled uploads are retained until delivery or cancellation. Cron deletes unused uploads after two hours from upload. Removing history does not delete Telegram messages. Review Cloudflare usage and pricing for your account.

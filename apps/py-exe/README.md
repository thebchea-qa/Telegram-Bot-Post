# Telegram Post Sender

Windows, Python 3.10 or newer with Tk. From the repository root:

```powershell
cd apps/py-exe
python -m pip install -r requirements.txt
python telegram_scheduler.py
```

1. Add the bot to the group or channel. For channels, grant **Post Messages**. For private chats, the recipient must start the bot.
2. Click **Save token**. The app verifies the bot with Telegram before replacing the saved token. It looks up saved destinations and up to 100 pending updates. Telegram has no full list of bot memberships. Use a dedicated bot: another polling client can conflict with this lookup. An active webhook prevents update lookup.
3. If a chat is missing, enter its numeric ID or public channel username and click **Add chat**. Alternatively, send a command to the bot in the group or publish a channel post, then click **Refresh**. Telegram can still reject a send, for example if permissions change.
4. Click rows to select or deselect them. **All** includes private chats. Check your selection before sending.
5. Enter text, insert links, and optionally attach one image (JPEG/PNG, up to 10 MB) or file (up to 50 MB). Text supports 4,096 characters, captions 1,024. The mobile preview approximates the layout. Telegram generates its own website previews.
6. Click **Send now**. Keep the app open until all destinations have a result in **Delivery history**. Check Telegram before retrying any delivery marked unknown. Posts queued by older versions are marked **Not sent** on startup and never sent automatically.

The database is in `%LOCALAPPDATA%\TelegramSchedulerPython`. Windows protects the token for the current user. Messages and attachment copies are stored locally without encryption. Removing the last row using an attachment removes its database entry. Removing a sent row does not delete the message on Telegram.

## Test and build

From `apps/py-exe`:

```powershell
python -m unittest -v
python -m pip install pyinstaller
python -m PyInstaller --onefile --windowed --name TelegramSender telegram_scheduler.py
```

Output: `dist\TelegramSender.exe`. The tests simulate Telegram with no live sends.

## Development

`telegram_scheduler.py` starts the window and handles UI events. `composer.py` owns the message editor and preview. `telegram_api.py` handles Telegram requests on background threads. Results go back to the UI thread, which owns the SQLite connection in `storage.py`. `credentials.py` handles Windows token protection.

Keep the existing data directory, `schedule.db` and `posts.due` column when upgrading. New deliveries use that column for the send time. Test database migrations with an in-memory database before opening a user's data.

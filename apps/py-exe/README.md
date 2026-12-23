# Telegram Post Scheduler

Windows, Python 3.10 or newer. Keep `telegram_scheduler.py`, `composer.py` and `telegram_api.py` together.

```powershell
cd "C:\Coding File\Telegram Post Scheduler"
python -m pip install -r requirements.txt
python telegram_scheduler.py
```

1. Add the bot to the group or channel. For channels, grant **Post Messages**. For private chats, the recipient must start the bot.
2. Click **Save token**. The app verifies the bot with Telegram before replacing the saved token. It looks up saved destinations and up to 100 pending updates. Telegram has no full list of bot memberships. Use a dedicated bot: another polling client can conflict with this lookup. An active webhook prevents update lookup.
3. If a chat is missing, enter its numeric ID or public channel username and click **Add chat**. Alternatively, send a command to the bot in the group or publish a channel post, then click **Refresh**. Telegram can still reject a send, for example if permissions change.
4. Click rows to select or deselect them. **All** includes private chats. Check your selection before sending.
5. Enter text, insert links, and optionally attach one image (JPEG/PNG, up to 10 MB) or file (up to 50 MB). Text supports 4,096 characters, captions 1,024. The mobile preview approximates the layout. Telegram generates its own website previews.
6. Choose **Send immediately** to queue for the next available send, or pick a local date and time and click **Schedule**. The app sends one destination at a time. Leave it running with the computer awake and online. Overdue queued posts send on restart. Check Telegram before retrying any delivery marked unknown.

The database is in `%LOCALAPPDATA%\TelegramSchedulerPython`. Windows protects the token for the current user. Messages and attachment copies are stored locally without encryption. Removing the last row using an attachment removes its database entry. Removing a sent row does not delete the message on Telegram.

## Test and build

```powershell
python -m unittest -v
python -m pip install pyinstaller
python -m PyInstaller --onefile --windowed --name TelegramScheduler telegram_scheduler.py
```

Output: `dist\TelegramScheduler.exe`. The tests simulate Telegram with no live sends.

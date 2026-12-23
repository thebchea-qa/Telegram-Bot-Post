CREATE TABLE IF NOT EXISTS sessions (digest TEXT PRIMARY KEY, expires INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS attempts (ip TEXT PRIMARY KEY, hits INTEGER, expires INTEGER);
CREATE TABLE IF NOT EXISTS chats (
  bot TEXT, id TEXT, title TEXT, type TEXT, rights TEXT, PRIMARY KEY(bot,id)
);
CREATE TABLE IF NOT EXISTS uploads (
  key TEXT PRIMARY KEY, bot TEXT, name TEXT, kind TEXT, created INTEGER
);
CREATE TABLE IF NOT EXISTS posts (
  id INTEGER PRIMARY KEY, bot TEXT, chat TEXT, title TEXT, message TEXT, due INTEGER,
  media TEXT, filename TEXT, status TEXT DEFAULT 'Queued', started INTEGER, detail TEXT
);
CREATE INDEX IF NOT EXISTS pending ON posts(bot,status,due);
CREATE INDEX IF NOT EXISTS attachments ON posts(media);

import type { BotStorage } from './storage.js';
import type { Chat } from './models.js';

export type Bot = Awaited<ReturnType<typeof connect>>;
type Update = Record<string, { chat?: { id: number } } | undefined>;

export class Rejected extends Error {
  readonly status: number;
  constructor(message: string, status = 400) {
    super(message);
    this.status = status;
  }
}

// All Telegram calls go through the server so the bot token never reaches the browser.
export async function connect(botId: string) {
  const base = `api/bots/${encodeURIComponent(botId)}/telegram`;
  async function call(method: string, data: Record<string, string | number | File> = {}) {
    const upload = data.photo || data.document;
    const body = upload ? new FormData() : new URLSearchParams();
    for (const [key, value] of Object.entries(data)) {
      if (body instanceof FormData && value instanceof File) body.set(key, value);
      else body.set(key, String(value));
    }
    let reply;
    try {
      const response = await fetch(new URL(`${base}/${method}`, document.baseURI), {
        method: 'POST',
        body,
        redirect: 'error',
        credentials: 'same-origin',
        cache: 'no-store',
        referrerPolicy: 'no-referrer',
        signal: AbortSignal.timeout(upload ? 90000 : 20000),
      });
      if (response.status >= 500) throw new Error();
      reply = await response.json();
      if (typeof reply.ok !== 'boolean') throw new Error();
    } catch {
      throw new Error('Could not confirm a response from Telegram. Check your connection.');
    }
    if (!reply.ok) {
      if (reply.error_code === 401)
        throw new Rejected(
          !reply.description || reply.description === 'Unauthorized'
            ? 'Invalid or revoked bot token. Check @BotFather.'
            : reply.description,
          401,
        );
      const reason = String(reply.description || 'Telegram rejected this request');
      throw new Rejected(reason, reply.error_code);
    }
    return reply.result;
  }
  const me = await call('getMe');
  return { id: String(me.id), username: me.username, call };
}

async function validate(bot: Bot, id: string): Promise<Chat> {
  const chat = await bot.call('getChat', { chat_id: id });
  let rights = ['text', 'photo', 'document'];
  if (chat.type !== 'private') {
    const member = await bot.call('getChatMember', { chat_id: chat.id, user_id: bot.id });
    const admin = ['administrator', 'creator'].includes(member.status);
    if (chat.type === 'channel') {
      if (!admin || !(member.can_post_messages || member.status === 'creator'))
        throw new Rejected('Grant the bot Post Messages permission.');
    } else if (!admin) {
      const restricted = member.status === 'restricted' && member.is_member;
      if (member.status !== 'member' && !restricted)
        throw new Rejected('Add the bot to this group first.');
      const permissions = restricted ? member : chat.permissions;
      rights = rights.filter(
        (_, i) => permissions?.[['can_send_messages', 'can_send_photos', 'can_send_documents'][i]],
      );
      if (!rights.length) throw new Rejected('The bot cannot post in this group.');
    }
  }
  const title =
    chat.title || [chat.first_name, chat.last_name].filter(Boolean).join(' ') || String(chat.id);
  return { id: String(chat.id), title, type: chat.type, rights };
}

export async function discover(bot: Bot, storage: BotStorage, manual?: string) {
  const saved = await storage.chats();
  const chats = new Map(saved.map((c) => [c.id, c]));
  const notes: string[] = [],
    ids = new Set<string>();
  if (manual) {
    if (!/^(@\w+|-?[1-9]\d{0,16})$/.test(manual)) throw new Error('Enter a chat ID or @channel.');
    ids.add(manual);
  } else {
    try {
      const updates: Update[] = await bot.call('getUpdates', { limit: 100, timeout: 0 });
      for (const update of updates)
        for (const item of Object.values(update)) if (item?.chat?.id) ids.add(String(item.chat.id));
    } catch {
      notes.push(
        'Updates unavailable. Check for another poller or webhook, or add a chat manually.',
      );
    }
    for (const c of saved) ids.add(c.id);
  }
  if (ids.size > 18) notes.push('Checking 18 recent chats. Add others by ID.');
  const changes = [],
    removed = [];
  let added;
  for (const id of [...ids].slice(0, 18)) {
    try {
      const c = await validate(bot, id);
      chats.set(c.id, c);
      if (manual) added = c.id;
      changes.push(c);
    } catch (error) {
      if (manual) throw error;
      if (error instanceof Rejected && [400, 403].includes(error.status)) {
        chats.delete(id);
        removed.push(id);
        notes.push(`${id}: ${error.message}`);
      } else {
        notes.push('Telegram unavailable. Some saved permissions may be out of date.');
        break;
      }
    }
  }
  await storage.updateChats(changes, removed);
  return { chats: [...chats.values()], notes, added };
}

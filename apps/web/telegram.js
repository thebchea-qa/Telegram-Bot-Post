export class Problem extends Error {
  constructor(message, status = 400) {
    super(message);
    this.status = status;
  }
}

async function telegram(env, method, data = {}) {
  const upload = data instanceof FormData;
  const response = await fetch(`https://api.telegram.org/bot${env.BOT_TOKEN}/${method}`, {
    method: 'POST', redirect: 'manual', signal: AbortSignal.timeout(upload ? 90000 : 15000),
    body: upload ? data : JSON.stringify(data),
    headers: upload ? {} : {'Content-Type': 'application/json'}
  });
  if (response.status >= 300 && response.status < 400) throw new Error('Unexpected redirect');
  const reply = await response.json();
  if (response.status >= 500) throw new Error('Telegram unavailable');
  if (!reply.ok) {
    const reason = String(reply.description || 'Telegram rejected this request');
    throw new Problem(reason.replaceAll(env.BOT_TOKEN, '[hidden]'), 422);
  }
  return reply.result;
}

export const botId = env => env.BOT_TOKEN.split(':')[0];

async function validate(env, id) {
  const chat = await telegram(env, 'getChat', {chat_id:id});
  let rights = ['text','photo','document'];
  if (chat.type !== 'private') {
    const member = await telegram(env, 'getChatMember', {chat_id:chat.id, user_id:Number(botId(env))});
    const admin = ['administrator','creator'].includes(member.status);
    if (chat.type === 'channel') {
      if (!admin || !(member.can_post_messages || member.status === 'creator'))
        throw new Problem('Grant the bot Post Messages permission.');
    } else if (!admin) {
      const restricted = member.status === 'restricted' && member.is_member;
      if (member.status !== 'member' && !restricted) throw new Problem('Add the bot to this group first.');
      const p = restricted ? member : chat.permissions;
      rights = rights.filter((_, i) => p?.[['can_send_messages','can_send_photos','can_send_documents'][i]]);
      if (!rights.length) throw new Problem('The bot cannot post in this group.');
    }
  }
  return {id:String(chat.id), title:chat.title || [chat.first_name,chat.last_name].filter(Boolean).join(' ') || String(chat.id),
          type:chat.type, rights:rights.join(',')};
}

export async function sync(env, manual) {
  const bot = botId(env);
  const me = await telegram(env, 'getMe');
  const saved = (await env.DB.prepare('SELECT * FROM chats WHERE bot=?').bind(bot).all()).results;
  const chats = new Map(saved.map(c => [c.id, c]));
  const notes = [];
  const ids = new Set();
  if (manual) {
    if (!/^(@\w+|-?[1-9]\d{0,16})$/.test(manual)) throw new Problem('Enter a chat ID or @channel.');
    ids.add(manual);
  } else {
    try {
      // Leave pending updates unconfirmed, and never remove a webhook.
      const updates = await telegram(env, 'getUpdates', {limit:100, timeout:0});
      for (const update of updates)
        for (const item of Object.values(update)) if (item?.chat?.id) ids.add(String(item.chat.id));
    } catch {
      notes.push('Updates unavailable. Check for another poller or webhook, or add a chat manually.');
    }
    for (const c of saved) ids.add(c.id);
  }
  // Bound subrequests on the Workers free plan. Previously verified chats remain available.
  if (ids.size > 18) notes.push('Showing saved chats and checking 18 recent chats. Add others by ID.');
  const changes = [];
  let added;
  for (const id of [...ids].slice(0,18)) {
    try {
      const c = await validate(env, id);
      chats.set(c.id,c);
      if (manual) added = c.id;
      changes.push(env.DB.prepare('INSERT OR REPLACE INTO chats VALUES (?,?,?,?,?)')
        .bind(bot,c.id,c.title,c.type,c.rights));
    } catch (error) {
      if (manual) throw error;
      if (error instanceof Problem) {
        chats.delete(id);
        changes.push(env.DB.prepare('DELETE FROM chats WHERE bot=? AND id=?').bind(bot,id));
        notes.push(`${id}: ${error.message}`);
      } else {
        notes.push('Telegram unavailable. Some saved permissions may be out of date.');
        break;
      }
    }
  }
  if (changes.length) await env.DB.batch(changes);
  return {username:me.username, chats:[...chats.values()], notes, added};
}

export async function deliver(env, post) {
  if (!post.media) return telegram(env, 'sendMessage', {chat_id:post.chat, text:post.message});
  const file = await env.FILES.get(post.media);
  if (!file) throw new Problem('Attachment missing.');
  const kind = file.customMetadata.kind;
  const form = new FormData();
  form.set('chat_id',post.chat);
  form.set('caption',post.message);
  form.set(kind,await file.blob(),post.filename);
  return telegram(env,kind === 'photo' ? 'sendPhoto' : 'sendDocument',form);
}

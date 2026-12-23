import type { Attachment, Chat, Draft, Post } from './models.js';
import type { BotStorage } from './storage.js';
import { Rejected, type Bot } from './telegram.js';

export const messageLimit = (attachment?: Attachment) => (attachment ? 1024 : 4096);

export function validateAttachment({ file, kind }: Attachment) {
  const maxMB = kind === 'photo' ? 10 : 50;
  if (!file.size || file.size > maxMB * 1e6)
    throw new Error(`Choose a nonempty file up to ${maxMB} MB.`);
  if (kind === 'photo' && !['image/jpeg', 'image/png'].includes(file.type))
    throw new Error('Choose a JPEG or PNG image.');
}

// Check the entire selection before the first irreversible API call.
export function prepareDelivery(targets: Chat[], draft: Draft) {
  const chats = [...new Map(targets.map((chat) => [chat.id, chat])).values()];
  const { message, attachment } = draft;
  if (!chats.length || chats.length > 30) throw new Error('Choose 1–30 destinations.');
  if (attachment) validateAttachment(attachment);
  if ((!attachment && !message.trim()) || [...message].length > messageLimit(attachment))
    throw new Error('Enter a message within the character limit or attach a file.');
  for (const chat of chats) {
    if (!chat.rights.includes(attachment?.kind ?? 'text'))
      throw new Error(`Check posting permissions for ${chat.title}.`);
  }
  return { chats, draft };
}

export async function sendNow(
  bot: Bot,
  storage: Pick<BotStorage, 'save'>,
  { chats, draft: { message, attachment } }: ReturnType<typeof prepareDelivery>,
  progress: (chat: Chat, index: number) => void,
) {
  let sent = 0;
  for (const [index, chat] of chats.entries()) {
    // Leave an interrupted request as Unknown. Never retry it automatically.
    const post: Post = {
      id: crypto.randomUUID(),
      time: Date.now(),
      chat: chat.id,
      title: chat.title,
      message,
      filename: attachment?.file.name,
      status: 'Unknown',
      detail: 'Check Telegram before resending.',
    };
    await storage.save(post);
    progress(chat, index + 1);
    try {
      if (attachment) {
        const { kind, file } = attachment;
        await bot.call(kind === 'photo' ? 'sendPhoto' : 'sendDocument', {
          chat_id: chat.id,
          caption: message,
          [kind]: file,
        });
      } else {
        await bot.call('sendMessage', { chat_id: chat.id, text: message });
      }
      post.status = 'Sent';
      post.detail = '';
      sent++;
    } catch (error) {
      if (error instanceof Rejected) {
        post.status = 'Rejected';
        post.detail = error.message;
      }
    }
    await storage.save(post);
  }
  return { sent, count: chats.length };
}

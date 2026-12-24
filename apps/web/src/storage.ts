import type { Chat, Post, MessageTemplate } from './models.js';
import { api } from './api.js';

export type BotStorage = Awaited<ReturnType<typeof openStorage>>;

// Server-side storage scoped to the signed-in account and verified bot ID.
export async function openStorage(botId: string) {
  const base = `bots/${encodeURIComponent(botId)}`;
  return {
    close: () => undefined,
    templates: () => api<MessageTemplate[]>(`${base}/templates`),
    saveTemplate: async (template: MessageTemplate) => {
      await api<{ ok: true }>(`${base}/templates`, { body: template });
    },
    deleteTemplate: async (id: string) => {
      await api<{ ok: true }>(`${base}/templates/${encodeURIComponent(id)}`, {
        method: 'DELETE',
      });
    },
    chats: () => api<Chat[]>(`${base}/chats`),
    updateChats: async (changes: Chat[], removed: string[]) => {
      await api<{ ok: true }>(`${base}/chats`, { body: { changes, removed } });
    },
    save: async (post: Post) => {
      await api<{ ok: true }>(`${base}/posts`, { body: post });
    },
    remove: async (id: string) => {
      await api<{ ok: true }>(`${base}/posts/${encodeURIComponent(id)}`, { method: 'DELETE' });
    },
    history: () => api<Post[]>(`${base}/posts`),
  };
}

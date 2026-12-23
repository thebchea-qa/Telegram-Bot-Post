import type { Chat, Post, MessageTemplate } from './models.js';

export type BotStorage = Awaited<ReturnType<typeof openStorage>>;

// Each verified bot gets a separate database. No credentials or file bytes.
export async function openStorage(botId: string) {
  const db = await new Promise<IDBDatabase>((resolve, reject) => {
    const request = indexedDB.open(`post-studio-${botId}`, 2);
    request.onupgradeneeded = (event) => {
      const db = request.result;
      if (event.oldVersion < 1) {
        db.createObjectStore('chats', { keyPath: 'id' });
        db.createObjectStore('posts', { keyPath: 'id' }).createIndex('time', 'time');
      }
      db.createObjectStore('templates', { keyPath: 'id' });
    };
    request.onblocked = () => reject(new Error('Close older Post Studio tabs, then reconnect.'));
    request.onerror = () => reject(new Error('Enable site storage to use Post Studio.'));
    request.onsuccess = () => {
      request.result.onversionchange = () => request.result.close();
      resolve(request.result);
    };
  });

  function run<T = void>(
    name: 'chats' | 'posts' | 'templates',
    mode: IDBTransactionMode,
    operation: (store: IDBObjectStore) => IDBRequest<T> | void,
  ) {
    return new Promise<T | undefined>((resolve, reject) => {
      const tx = db.transaction(name, mode);
      tx.onabort = () => reject(new Error('Browser storage failed. Check available space.'));
      const result = operation(tx.objectStore(name));
      tx.oncomplete = () => resolve(result?.result);
    });
  }

  return {
    close: () => db.close(),
    templates: async () =>
      (await run<MessageTemplate[]>('templates', 'readonly', (store) => store.getAll())) ?? [],
    saveTemplate: (template: MessageTemplate) =>
      run('templates', 'readwrite', (store) => store.put(template)),
    deleteTemplate: (id: string) => run('templates', 'readwrite', (store) => store.delete(id)),
    chats: async () => (await run<Chat[]>('chats', 'readonly', (store) => store.getAll())) ?? [],
    updateChats: (changes: Chat[], removed: string[]) =>
      run('chats', 'readwrite', (store) => {
        for (const id of removed) store.delete(id);
        for (const chat of changes) store.put(chat);
      }),
    save: (post: Post) => run('posts', 'readwrite', (store) => store.put(post)),
    remove: (id: string) => run('posts', 'readwrite', (store) => store.delete(id)),
    async history() {
      const rows: Post[] = [];
      await run('posts', 'readonly', (store) => {
        const request = store.index('time').openCursor(null, 'prev');
        request.onsuccess = () => {
          const cursor = request.result;
          if (!cursor) return;
          rows.push(cursor.value);
          if (rows.length < 500) cursor.continue();
        };
      });
      return rows;
    },
  };
}

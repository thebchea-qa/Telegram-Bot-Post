import type { Chat } from '../models.js';
import type { BotStorage } from '../storage.js';
import { discover, type Bot } from '../telegram.js';
import { byId, errorMessage, node } from './dom.js';

export function setupDestinations(bot: Bot, storage: BotStorage) {
  const search = byId<HTMLInputElement>('search');
  const manual = byId<HTMLInputElement>('chat');
  const syncButton = byId<HTMLButtonElement>('sync');
  const form = byId<HTMLFormElement>('add');
  const list = byId('chats');
  const info = byId('info');
  const selected = new Set<string>();
  let chats: Chat[] = [];

  const targets = () => chats.filter((chat) => selected.has(chat.id));
  function visible() {
    const query = search.value.trim().toLowerCase();
    return chats.filter((chat) => `${chat.title} ${chat.id}`.toLowerCase().includes(query));
  }
  function updateSelection() {
    byId('count').textContent = `${selected.size} selected`;
    byId('recipient').textContent = targets()[0]?.title || 'Your channel';
  }
  function render() {
    list.replaceChildren();
    for (const chat of visible()) {
      const label = node('label');
      const check = node('input');
      check.type = 'checkbox';
      check.checked = selected.has(chat.id);
      check.onchange = () => {
        if (check.checked) selected.add(chat.id);
        else selected.delete(chat.id);
        updateSelection();
      };
      const name = node('div', chat.title);
      name.append(node('span', `${chat.type} · ${chat.id}`));
      label.append(check, name);
      list.append(label);
    }
    if (!list.childElementCount) list.append(node('p', 'No matching chats.'));
    updateSelection();
  }
  async function sync(chat = '') {
    if (syncButton.disabled) return;
    syncButton.disabled = form.inert = true;
    info.textContent = 'Checking bot and chat permissions…';
    try {
      const result = await discover(bot, storage, chat);
      if (!list.isConnected) return;
      chats = result.chats;
      const available = new Set(chats.map((c) => c.id));
      for (const id of selected) if (!available.has(id)) selected.delete(id);
      if (result.added) {
        selected.add(result.added);
        manual.value = search.value = '';
      }
      info.textContent =
        result.notes.slice(0, 2).join(' ') ||
        'Showing saved and recent chats. Add missing chats by ID or public username.';
      render();
    } catch (error) {
      info.textContent = errorMessage(error);
    } finally {
      syncButton.disabled = form.inert = false;
    }
  }
  syncButton.onclick = () => sync();
  form.onsubmit = (event) => {
    event.preventDefault();
    void sync(manual.value.trim());
  };
  search.oninput = render;
  byId('all').onclick = () => {
    for (const chat of visible()) selected.add(chat.id);
    render();
  };
  byId('clear').onclick = () => {
    selected.clear();
    render();
  };
  void sync();
  return targets;
}

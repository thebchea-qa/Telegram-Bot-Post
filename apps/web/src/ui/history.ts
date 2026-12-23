import type { Post } from '../models.js';
import type { BotStorage } from '../storage.js';
import { byId, errorMessage, node, notify } from './dom.js';

export function setupHistory(storage: BotStorage) {
  const list = byId('posts');
  const filter = byId<HTMLSelectElement>('filter');
  let posts: Post[] = [];
  async function refresh() {
    try {
      posts = await storage.history();
      render();
    } catch (error) {
      notify(errorMessage(error), true);
    }
  }
  function render() {
    list.replaceChildren();
    for (const post of posts) {
      if (filter.selectedIndex && post.status !== filter.value) continue;
      const row = node('div');
      row.className = 'post';
      const name = node('div', post.title);
      name.append(node('span', post.chat));
      const text = node('div', post.message.slice(0, 140) + (post.message.length > 140 ? '…' : ''));
      if (post.filename) text.append(node('span', post.filename));
      const status = node('div');
      const badge = node('b', post.status);
      badge.className = post.status;
      status.append(badge);
      if (post.detail) status.append(node('span', post.detail));
      const remove = node('button', 'Remove');
      remove.onclick = async () => {
        if (!confirm(`Remove this entry for ${post.title}?`)) return;
        try {
          await storage.remove(post.id);
          await refresh();
        } catch (error) {
          notify(errorMessage(error), true);
        }
      };
      row.append(node('time', new Date(post.time).toLocaleString()), name, text, status, remove);
      list.append(row);
    }
    if (!list.childElementCount) list.append(node('p', 'No posts to display.'));
  }
  byId('reload').onclick = refresh;
  filter.onchange = render;
  void refresh();
  return refresh;
}

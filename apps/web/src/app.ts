import { logout as signOut } from './api.js';
import { connect, type Bot } from './telegram.js';
import { openStorage, type BotStorage } from './storage.js';
import { prepareDelivery, sendNow } from './delivery.js';
import { byId, errorMessage, notify } from './ui/dom.js';
import { setupComposer } from './ui/composer.js';
import { setupDestinations } from './ui/destinations.js';
import { setupHistory } from './ui/history.js';
import { setupLogin } from './ui/login.js';
import { setupBots } from './ui/bots.js';
import { setupTemplates } from './ui/templates.js';

const logout = byId<HTMLButtonElement>('logout');
const switcher = byId('bots');
const select = byId<HTMLSelectElement>('botList');
const connectButton = byId<HTMLButtonElement>('connect');
const identity = byId('identity');
const emptyWorkspace = byId('workspace').cloneNode(true) as HTMLElement;

void setupLogin((initialBots) => {
  const panel = byId('botManager');
  const availableBots = setupBots(initialBots);
  byId('botConfigStatus').textContent = '';
  switcher.hidden = logout.hidden = false;
  select.onchange = () => {
    identity.textContent = '';
  };
  let disconnect: (() => boolean) | undefined;
  connectButton.onclick = async () => {
    if (disconnect) {
      if (!disconnect()) return;
      disconnect = undefined;
      panel.hidden = false;
      select.disabled = false;
      identity.textContent = '';
      connectButton.textContent = 'Connect';
      select.focus();
      return;
    }
    const selected = availableBots()[select.selectedIndex];
    if (connectButton.disabled || !selected) return;
    panel.hidden = true;
    connectButton.disabled = select.disabled = true;
    identity.textContent = 'Verifying bot…';
    identity.classList.remove('error');
    try {
      const bot = await connect(selected.id);
      disconnect = startWorkspace(bot, await openStorage(bot.id));
      connectButton.textContent = 'Switch bot';
    } catch (error) {
      identity.textContent = errorMessage(error);
      identity.classList.add('error');
      panel.hidden = false;
      select.disabled = false;
    } finally {
      connectButton.disabled = false;
    }
  };
});
logout.onclick = async () => {
  logout.disabled = true;
  try {
    await signOut();
  } catch {
    // Reloading still clears this page; an expired session is harmless.
  }
  location.reload();
};
window.addEventListener('pagehide', () => {
  byId('workspace').hidden = switcher.hidden = logout.hidden = true;
  byId<HTMLFormElement>('login').reset();
  byId<HTMLFormElement>('botForm').reset();
  byId<HTMLFormElement>('passwordForm').reset();
});
window.addEventListener('pageshow', (event) => {
  if (event.persisted) location.reload();
});

function startWorkspace(bot: Bot, storage: BotStorage) {
  const workspace = byId('workspace');
  const composer = setupComposer();
  setupTemplates(storage);
  const targets = setupDestinations(bot, storage);
  const refresh = setupHistory(storage);
  identity.textContent = '@' + bot.username;
  byId('zone').textContent = Intl.DateTimeFormat().resolvedOptions().timeZone;
  workspace.hidden = false;

  byId('now').onclick = async () => {
    if (workspace.inert) return;
    let delivery;
    try {
      delivery = prepareDelivery(targets(), composer.draft());
    } catch (error) {
      return notify(errorMessage(error), true);
    }
    const names = delivery.chats.map((chat) => chat.title).join('\n');
    if (!confirm(`Send as @${bot.username} to ${delivery.chats.length} destination(s)?\n${names}`))
      return;
    workspace.inert = switcher.inert = logout.disabled = true;
    try {
      const { sent, count } = await sendNow(bot, storage, delivery, (chat, index) =>
        notify(`Sending ${index} of ${delivery.chats.length} · ${chat.title}`),
      );
      composer.clear();
      notify(
        `Sent to ${sent} of ${count} destinations. See delivery history below.`,
        sent !== count,
      );
    } catch (error) {
      notify(`${errorMessage(error)} Check Telegram before retrying.`, true);
    } finally {
      await refresh();
      workspace.inert = switcher.inert = logout.disabled = false;
    }
  };

  return () => {
    const draft = composer.draft();
    if (
      (draft.message || draft.attachment) &&
      !confirm('Discard the current draft and switch bots?')
    )
      return false;
    composer.clear();
    workspace.replaceWith(emptyWorkspace.cloneNode(true));
    storage.close();
    return true;
  };
}

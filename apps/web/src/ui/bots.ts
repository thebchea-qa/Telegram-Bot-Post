import {
  changePassword,
  createBot,
  deleteBot,
  listBots,
  setDefaultBot,
  updateBot,
  type SavedBot,
} from '../api.js';
import { byId, errorMessage, node } from './dom.js';

export function setupBots(initial: SavedBot[]) {
  const panel = byId('botManager');
  const rows = byId('botRows');
  const select = byId<HTMLSelectElement>('botList');
  const status = byId('identity');
  const dialog = byId<HTMLDialogElement>('botDialog');
  const form = byId<HTMLFormElement>('botForm');
  const name = byId<HTMLInputElement>('botName');
  const token = byId<HTMLInputElement>('token');
  const makeDefault = byId<HTMLInputElement>('makeDefault');
  const error = byId('botError');
  let bots = initial;
  let editing: SavedBot | undefined;
  const availableBots = () => bots;
  const idOf = (bot: SavedBot) => bot.id;

  function openEditor(bot?: SavedBot) {
    editing = bot;
    form.reset();
    error.textContent = '';
    byId('botHeading').textContent = bot ? 'Edit bot' : 'Add Bot';
    name.value = bot?.name ?? '';
    token.required = !bot;
    token.placeholder = bot
      ? 'Leave blank to keep the current token'
      : 'Paste your token from @BotFather';
    makeDefault.checked = bot ? bot.isDefault : !bots.length;
    makeDefault.disabled = bot ? bot.isDefault : !bots.length;
    dialog.showModal();
    name.focus();
  }

  function render(selectedId?: string) {
    rows.replaceChildren();
    select.replaceChildren();
    if (!bots.length) {
      rows.append(node('p', 'Add your first Telegram bot to start sending messages.'));
      select.add(new Option('No saved bots', ''));
    }
    bots.forEach((bot, index) => {
      select.add(new Option(bot.isDefault ? `${bot.name} (default)` : bot.name, bot.id));
      const row = node('div');
      row.className = 'row';
      row.append(node('strong', bot.name));
      if (bot.isDefault) {
        const badge = node('span', 'Default');
        badge.className = 'defaultBadge';
        row.append(badge);
      }
      if (index > 0) {
        const setDefault = node('button', 'Set default');
        setDefault.className = 'plain';
        setDefault.onclick = () => mutate(() => setDefaultBot(idOf(bot)));
        row.append(setDefault);
      }
      const edit = node('button', 'Edit');
      edit.onclick = () => openEditor(bot);
      const remove = node('button', 'Delete');
      remove.className = 'danger';
      remove.onclick = () => {
        if (
          confirm(
            `Delete ${bot.name}? Its saved chats, templates and history remain on the server.`,
          )
        )
          void mutate(() => deleteBot(idOf(bot)));
      };
      row.append(edit, remove);
      rows.append(row);
    });
    const selected = bots.findIndex((bot) => bot.id === selectedId);
    select.selectedIndex = selected >= 0 ? selected : 0;
    byId<HTMLButtonElement>('connect').disabled = select.disabled = !bots.length;
  }

  async function mutate(action: () => Promise<unknown>, selectedId?: string) {
    if (panel.inert) return;
    panel.inert = true;
    status.textContent = '';
    status.classList.remove('error');
    try {
      await action();
      bots = await listBots();
      render(selectedId);
      if (dialog.open) dialog.close();
    } catch (e) {
      const target = dialog.open ? error : status;
      target.classList.add('error');
      target.textContent = errorMessage(e);
    } finally {
      panel.inert = false;
    }
  }

  byId('addBot').onclick = () => openEditor();
  byId('cancelBot').onclick = () => dialog.close();
  dialog.onclose = () => form.reset();
  form.onsubmit = async (event) => {
    event.preventDefault();
    if (panel.inert) return;
    try {
      const label = name.value.trim();
      if (!editing) {
        await mutate(
          () =>
            createBot({
              name: label,
              token: token.value.trim(),
              makeDefault: makeDefault.checked,
            }),
          undefined,
        );
      } else {
        const changed = await updateBot(editing.id, {
          name: label,
          token: token.value.trim() || undefined,
        });
        if (makeDefault.checked && !editing.isDefault) await setDefaultBot(editing.id);
        bots = await listBots();
        render(changed.id);
        dialog.close();
      }
    } catch (e) {
      error.textContent = errorMessage(e);
    }
  };
  render();
  setupPasswordChange();
  return availableBots;
}

function setupPasswordChange() {
  const dialog = byId<HTMLDialogElement>('passwordDialog');
  const form = byId<HTMLFormElement>('passwordForm');
  const error = byId('passwordError');
  byId('changePassword').onclick = () => {
    error.textContent = '';
    dialog.showModal();
  };
  byId('cancelPassword').onclick = () => dialog.close();
  dialog.oncancel = (event) => {
    if (form.inert) event.preventDefault();
  };
  dialog.onclose = () => form.reset();
  form.onsubmit = async (event) => {
    event.preventDefault();
    if (form.inert) return;
    form.inert = true;
    error.textContent = '';
    try {
      const current = byId<HTMLInputElement>('currentPassword').value;
      const next = byId<HTMLInputElement>('newPassword').value;
      if (next !== byId<HTMLInputElement>('confirmNewPassword').value)
        throw new Error('New passwords do not match.');
      await changePassword(current, next);
      dialog.close();
      byId('identity').classList.remove('error');
      byId('identity').textContent = 'Password changed.';
    } catch (e) {
      error.textContent = errorMessage(e);
    } finally {
      form.inert = false;
    }
  };
}

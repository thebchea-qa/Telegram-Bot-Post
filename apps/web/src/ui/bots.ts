import { saveBot, type BotVault, type SavedBot } from '../vault.js';
import { byId, errorMessage, node } from './dom.js';

export function setupBots(vault: BotVault, local: boolean, configured: SavedBot[]) {
  const panel = byId('bots');
  const rows = byId('botRows');
  const select = byId<HTMLSelectElement>('botList');
  const status = byId('identity');
  const dialog = byId<HTMLDialogElement>('botDialog');
  const form = byId<HTMLFormElement>('botForm');
  const name = byId<HTMLInputElement>('botName');
  const token = byId<HTMLInputElement>('token');
  const makeDefault = byId<HTMLInputElement>('makeDefault');
  const error = byId('botError');
  let editing = -1;
  const idOf = (bot: SavedBot) => bot.token.split(':')[0];
  const availableBots = () => {
    const configuredIds = new Set(configured.map(idOf));
    return [...vault.bots.filter((bot) => !configuredIds.has(idOf(bot))), ...configured];
  };

  function openEditor(index: number) {
    editing = index;
    const bot = vault.bots[index];
    form.reset();
    error.textContent = '';
    byId('botHeading').textContent = bot ? 'Edit bot' : 'Add Bot';
    name.value = bot?.name ?? '';
    token.required = !bot;
    token.placeholder = bot
      ? 'Leave blank to keep the current token'
      : 'Paste your token from @BotFather';
    makeDefault.checked = makeDefault.disabled = index === 0 || !vault.bots.length;
    dialog.showModal();
    name.focus();
  }

  function render(selected?: SavedBot) {
    const bots = availableBots();
    rows.replaceChildren();
    select.replaceChildren();
    if (!bots.length) {
      rows.append(node('p', 'Add your first Telegram bot to start sending messages.'));
      select.add(new Option('No saved bots', ''));
    }
    bots.forEach((bot, index) => {
      select.add(new Option(index === 0 ? `${bot.name} (default)` : bot.name, String(index)));
      const row = node('div');
      row.className = 'row';
      row.append(node('strong', bot.name));
      if (index === 0) {
        const badge = node('span', 'Default');
        badge.className = 'defaultBadge';
        row.append(badge);
      }
      const savedIndex = vault.bots.indexOf(bot);
      if (savedIndex === -1) {
        row.append(node('span', 'Edit in .env'));
        rows.append(row);
        return;
      }
      if (index > 0) {
        const setDefault = node('button', 'Set default');
        setDefault.className = 'plain';
        setDefault.onclick = () => update([bot, ...vault.bots.filter((item) => item !== bot)]);
        row.append(setDefault);
      }
      const edit = node('button', 'Edit');
      edit.onclick = () => openEditor(savedIndex);
      const remove = node('button', 'Delete');
      remove.className = 'danger';
      remove.onclick = () => {
        if (
          confirm(
            `Delete ${bot.name} from this browser's bot list? Local chats, history and templates will remain.`,
          )
        )
          void update(vault.bots.filter((item) => item !== bot));
      };
      row.append(edit, remove);
      rows.append(row);
    });
    select.selectedIndex = selected ? Math.max(0, bots.indexOf(selected)) : 0;
    byId<HTMLButtonElement>('connect').disabled = select.disabled = !bots.length;
  }

  async function update(next: SavedBot[], selected?: SavedBot) {
    if (panel.inert) return;
    panel.inert = true;
    status.textContent = '';
    status.classList.remove('error');
    try {
      await vault.persist(next);
      render(selected);
      dialog.close();
    } catch (e) {
      const target = dialog.open ? error : status;
      target.classList.add('error');
      target.textContent = errorMessage(e);
    } finally {
      panel.inert = false;
    }
  }

  byId('addBot').onclick = () => openEditor(-1);
  byId('cancelBot').onclick = () => dialog.close();
  dialog.onclose = () => form.reset();
  form.onsubmit = async (event) => {
    event.preventDefault();
    try {
      const next = saveBot(vault.bots, name.value, token.value.trim(), editing);
      let index = editing < 0 ? next.length - 1 : editing;
      if (makeDefault.checked && index > 0) {
        next.unshift(...next.splice(index, 1));
        index = 0;
      }
      if (configured.some((bot) => idOf(bot) === idOf(next[index])))
        throw new Error('This bot is configured in .env. Update it there.');
      await update(next, next[index]);
    } catch (e) {
      error.textContent = errorMessage(e);
    }
  };
  render();
  byId('changePassword').hidden = local;
  if (!local) setupPasswordChange(vault);
  return availableBots;
}

function setupPasswordChange(vault: BotVault) {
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
      await vault.changePassword(current, next);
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

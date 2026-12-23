import type { MessageTemplate } from '../models.js';
import type { BotStorage } from '../storage.js';
import { messageLimit } from '../delivery.js';
import { byId, errorMessage, notify } from './dom.js';

export function setupTemplates(storage: BotStorage) {
  const select = byId<HTMLSelectElement>('templates');
  const message = byId<HTMLTextAreaElement>('message');
  const use = byId<HTMLButtonElement>('useTemplate');
  const create = byId<HTMLButtonElement>('newTemplate');
  const actions = byId('templateActions');
  const dialog = byId<HTMLDialogElement>('templateDialog');
  const form = byId<HTMLFormElement>('templateForm');
  const name = byId<HTMLInputElement>('templateName');
  const text = byId<HTMLTextAreaElement>('templateText');
  const error = byId('templateError');
  let templates: MessageTemplate[] = [];
  let editing: MessageTemplate | undefined;
  const selected = () => templates.find((item) => item.id === select.value);

  function updateActions() {
    actions.hidden = use.disabled = !selected();
  }
  function render(id = '') {
    templates.sort((a, b) => a.name.localeCompare(b.name));
    select.replaceChildren(new Option(templates.length ? 'Select template' : 'No templates', ''));
    for (const item of templates) select.add(new Option(item.name, item.id));
    select.value = id;
    select.disabled = !templates.length;
    updateActions();
  }
  function openEditor(item?: MessageTemplate) {
    editing = item;
    byId('templateHeading').textContent = item ? 'Edit template' : 'New template';
    name.value = item?.name ?? '';
    text.value = item?.text ?? message.value;
    error.textContent = '';
    dialog.showModal();
    name.focus();
  }
  select.onchange = updateActions;
  use.onclick = () => {
    const item = selected();
    if (!item) return;
    if (
      message.value &&
      message.value !== item.text &&
      !confirm('Replace the current message text?')
    )
      return;
    message.value = item.text;
    message.dispatchEvent(new Event('input'));
    message.focus();
  };
  create.onclick = () => openEditor();
  byId('editTemplate').onclick = () => openEditor(selected());
  byId('cancelTemplate').onclick = () => dialog.close();
  dialog.oncancel = (event) => {
    if (form.inert) event.preventDefault();
  };
  form.onsubmit = async (event) => {
    event.preventDefault();
    if (form.inert) return;
    form.inert = true;
    try {
      const title = name.value.trim();
      if (!title || !text.value.trim()) throw new Error('Enter a name and message.');
      if ([...text.value].length > messageLimit())
        throw new Error(`Use at most ${messageLimit()} characters.`);
      if (
        templates.some(
          (item) => item.id !== editing?.id && item.name.toLowerCase() === title.toLowerCase(),
        )
      )
        throw new Error('Choose a unique template name.');
      const item = { id: editing?.id ?? crypto.randomUUID(), name: title, text: text.value };
      await storage.saveTemplate(item);
      templates = templates.filter((entry) => entry.id !== item.id);
      templates.push(item);
      render(item.id);
      dialog.close();
    } catch (e) {
      error.textContent = errorMessage(e);
    } finally {
      form.inert = false;
    }
  };
  byId('deleteTemplate').onclick = async () => {
    const item = selected();
    if (!item || !confirm(`Delete template "${item.name}"?`)) return;
    actions.inert = true;
    try {
      await storage.deleteTemplate(item.id);
      templates = templates.filter((entry) => entry.id !== item.id);
      render();
    } catch (e) {
      if (select.isConnected) notify(errorMessage(e), true);
    } finally {
      actions.inert = false;
    }
  };
  create.disabled = select.disabled = use.disabled = true;
  storage
    .templates()
    .then((items) => {
      templates = items;
      render();
      create.disabled = false;
    })
    .catch((e) => {
      if (select.isConnected) notify(errorMessage(e), true);
    });
}

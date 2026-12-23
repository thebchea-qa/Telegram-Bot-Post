import type { Attachment, Draft } from '../models.js';
import { messageLimit, validateAttachment } from '../delivery.js';
import { byId, errorMessage, node, notify } from './dom.js';

export function setupComposer() {
  const input = byId<HTMLTextAreaElement>('message');
  const picture = byId<HTMLImageElement>('picture');
  const picker = byId<HTMLInputElement>('file');
  const copy = byId('copy');
  let attachment: Attachment | undefined;

  function preview() {
    const message = input.value;
    byId('length').textContent = `${[...message].length} / ${messageLimit(attachment)}`;
    copy.replaceChildren();
    for (const part of message.split(/(https?:\/\/\S+)/gi))
      copy.append(/^https?:\/\//i.test(part) ? node('u', part) : document.createTextNode(part));
    if (!message && !attachment) copy.append(node('span', 'Your message will appear here.'));
    byId('time').textContent = new Date().toLocaleTimeString([], {
      hour: '2-digit',
      minute: '2-digit',
    });
  }
  function attach(next?: Attachment) {
    if (next) validateAttachment(next);
    if (picture.src) URL.revokeObjectURL(picture.src);
    picture.removeAttribute('src');
    attachment = next;
    byId('attachment').hidden = !next;
    byId('filename').textContent = next?.file.name || '';
    byId('doc').textContent = next?.kind === 'document' ? next.file.name + '\n' : '';
    picture.hidden = next?.kind !== 'photo';
    if (next?.kind === 'photo') picture.src = URL.createObjectURL(next.file);
    picker.value = '';
    preview();
  }
  input.oninput = preview;
  byId('link').onclick = () => {
    const value = prompt('Paste an HTTP or HTTPS link')?.trim();
    if (!value) return;
    if (!/^https?:\/\/\S+$/i.test(value) || !URL.canParse(value))
      return notify('Enter a valid web address.', true);
    input.setRangeText(
      (input.selectionStart ? '\n' : '') + value + '\n',
      input.selectionStart,
      input.selectionEnd,
      'end',
    );
    input.focus();
    preview();
  };
  for (const kind of ['photo', 'document'] as const)
    byId(kind).onclick = () => {
      picker.accept = kind === 'photo' ? 'image/jpeg,image/png' : '';
      picker.value = '';
      picker.onchange = () => {
        const file = picker.files?.[0];
        if (!file) return;
        try {
          attach({ file, kind });
        } catch (error) {
          notify(errorMessage(error), true);
        }
      };
      picker.click();
    };
  byId('detach').onclick = () => attach();
  preview();
  return {
    draft: (): Draft => ({ message: input.value, attachment }),
    clear() {
      input.value = '';
      attach();
    },
  };
}

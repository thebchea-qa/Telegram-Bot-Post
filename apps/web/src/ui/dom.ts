export function byId<T extends HTMLElement = HTMLElement>(id: string) {
  const element = document.getElementById(id);
  if (!element) throw new Error(`Missing element #${id}`);
  return element as T;
}

export function node<K extends keyof HTMLElementTagNameMap>(tag: K, text = '') {
  const element = document.createElement(tag);
  element.textContent = text;
  return element;
}

export function notify(text: string, error = false) {
  const notice = byId('notice');
  notice.textContent = text;
  notice.classList.toggle('error', error);
}

export const errorMessage = (error: unknown) =>
  error instanceof Error ? error.message : 'Unexpected error.';

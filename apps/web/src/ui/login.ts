import { minimumPasswordLength, openVault, vaultKey, type BotVault, type SavedBot } from '../vault.js';
import { byId, errorMessage } from './dom.js';

const authUrl = new URL('_local/dashboard-auth', document.baseURI);

export async function setupLogin(onUnlock: (
  vault: BotVault, local: boolean, configured: SavedBot[], warnings: string[],
) => void) {
  const form = byId<HTMLFormElement>('login');
  const password = byId<HTMLInputElement>('password');
  const repeat = byId<HTMLInputElement>('repeatPassword');
  const button = byId<HTMLButtonElement>('signIn');
  const error = byId('loginError');
  let saved: string | null;
  const loopback = location.hostname === 'localhost' || location.hostname === '127.0.0.1';
  try {
    if (!window.isSecureContext || window.top !== window.self || !crypto.subtle)
      throw new Error('Open this page directly on localhost or HTTPS.');
    saved = localStorage.getItem(vaultKey);
    if (loopback) {
      const response = await fetch(authUrl, { cache: 'no-store' });
      if (response.status === 503)
        throw new Error('Set DASHBOARD_PASSWORD in apps/web/.env, then refresh.');
      if (!response.ok)
        throw new Error('Start the local dashboard with npm run dev.');
      byId('loginHelp').textContent = 'Enter the password configured for this local dashboard.';
    }
  } catch (e) {
    error.textContent = errorMessage(e);
    return;
  }
  const first = !loopback && saved === null;
  if (!loopback) password.minLength = minimumPasswordLength;
  if (first) {
    byId('loginTitle').textContent = 'Set up your dashboard';
    byId('loginHelp').textContent =
      `Create a password of at least ${minimumPasswordLength} characters for this browser.`;
    password.autocomplete = 'new-password';
    byId('confirmation').hidden = false;
    repeat.disabled = false;
    repeat.required = true;
    button.textContent = 'Create password & sign in';
  }
  button.disabled = false;
  window.addEventListener('storage', (event) => {
    if (event.key === vaultKey || event.key === null) location.reload();
  });
  form.onsubmit = async (event) => {
    event.preventDefault();
    if (button.disabled) return;
    button.disabled = form.inert = true;
    error.textContent = '';
    try {
      const secret = password.value;
      if (!loopback && secret.trim().length < minimumPasswordLength)
        throw new Error(`Use at least ${minimumPasswordLength} characters.`);
      if (first && secret !== repeat.value) throw new Error('Passwords do not match.');
      let configured: SavedBot[] = [];
      let warnings: string[] = [];
      if (loopback) {
        const response = await fetch(authUrl, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(secret),
        });
        const result = await response.json();
        if (!response.ok) throw new Error(result.error);
        configured = result.bots ?? [];
        warnings = result.warnings ?? [];
      }
      let vault: BotVault;
      try {
        vault = await openVault(saved, secret);
      } catch (e) {
        if (loopback && saved !== null && e instanceof Error &&
            e.message === 'Incorrect password or damaged bot data.')
          throw new Error('The configured password cannot unlock the saved bots. Set DASHBOARD_PASSWORD to your previous dashboard password.');
        throw e;
      }
      form.reset();
      form.hidden = true;
      onUnlock(vault, loopback, configured, warnings);
    } catch (e) {
      error.textContent = errorMessage(e);
    } finally {
      password.value = repeat.value = '';
      button.disabled = form.inert = false;
      if (!form.hidden) password.focus();
    }
  };
}

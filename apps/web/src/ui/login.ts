import { authStatus, listBots, login, setupAccount, type SavedBot } from '../api.js';
import { byId, errorMessage } from './dom.js';

export async function setupLogin(onUnlock: (bots: SavedBot[]) => void) {
  const form = byId<HTMLFormElement>('login');
  const username = byId<HTMLInputElement>('username');
  const password = byId<HTMLInputElement>('password');
  const repeat = byId<HTMLInputElement>('repeatPassword');
  const button = byId<HTMLButtonElement>('signIn');
  const error = byId('loginError');
  let status;
  try {
    if (!window.isSecureContext || window.top !== window.self)
      throw new Error('Open this page directly on localhost or HTTPS.');
    status = await authStatus();
  } catch (e) {
    error.textContent = errorMessage(e);
    return;
  }
  if (status.username) {
    try {
      const bots = await listBots();
      form.hidden = true;
      onUnlock(bots);
    } catch (e) {
      error.textContent = errorMessage(e);
    }
    return;
  }
  let setup = status.needsSetup;
  if (setup) {
    byId('loginTitle').textContent = 'Create your account';
    byId('loginHelp').textContent = 'Choose the username and password for this Post Studio server.';
    byId('confirmation').hidden = false;
    repeat.disabled = false;
    repeat.required = true;
    password.autocomplete = 'new-password';
    button.textContent = 'Create account';
  } else {
    password.autocomplete = 'current-password';
    button.textContent = 'Sign in';
  }
  button.disabled = false;
  form.onsubmit = async (event) => {
    event.preventDefault();
    if (button.disabled) return;
    button.disabled = form.inert = true;
    error.textContent = '';
    try {
      const name = username.value.trim();
      const secret = password.value;
      if (setup) {
        if (secret !== repeat.value) throw new Error('Passwords do not match.');
        await setupAccount(name, secret);
      } else {
        await login(name, secret);
      }
      const bots = await listBots();
      form.reset();
      form.hidden = true;
      onUnlock(bots);
    } catch (e) {
      error.textContent = errorMessage(e);
    } finally {
      password.value = repeat.value = '';
      button.disabled = form.inert = false;
      if (!form.hidden) (username.value.trim() ? password : username).focus();
    }
  };
  username.focus();
}

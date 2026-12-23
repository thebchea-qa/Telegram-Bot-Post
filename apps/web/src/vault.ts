export interface SavedBot {
  name: string;
  token: string;
}

export const vaultKey = 'post-studio.bot-vault.v1';
export const minimumPasswordLength = 6;
const encoder = new TextEncoder();

// The first entry is the default, including for lists saved by earlier versions.
export function saveBot(bots: SavedBot[], name: string, token: string, index = -1): SavedBot[] {
  if (index >= 0 && !token) token = bots[index].token;
  if (!/^\d+:[\w-]+$/.test(token)) throw new Error('Enter a valid token from @BotFather.');
  const id = token.split(':')[0];
  if (bots.some((bot, i) => i !== index && bot.token.startsWith(`${id}:`)))
    throw new Error('This bot is already saved. Choose Edit to change it.');
  const label = name.trim() || bots[index]?.name || `Bot ${id}`;
  if (label.length > 80 || /\d+:[\w-]+/.test(label))
    throw new Error('Use a short bot name without credentials.');
  if (bots.some((bot, i) => i !== index && bot.name.toLowerCase() === label.toLowerCase()))
    throw new Error('Choose a unique bot name.');
  const next = [...bots];
  next[index < 0 ? next.length : index] = { name: label, token };
  return next;
}

async function deriveKey(password: string, salt: Uint8Array<ArrayBuffer>) {
  const material = await crypto.subtle.importKey('raw', encoder.encode(password), 'PBKDF2', false, [
    'deriveKey',
  ]);
  return crypto.subtle.deriveKey(
    { name: 'PBKDF2', salt, iterations: 600_000, hash: 'SHA-256' },
    material,
    { name: 'AES-GCM', length: 256 },
    false,
    ['encrypt', 'decrypt'],
  );
}

// Version 1: 16-byte salt, 12-byte IV, then AES-GCM ciphertext with authentication tag.
async function sealBots(bots: SavedBot[], key: CryptoKey, salt: Uint8Array) {
  const iv = crypto.getRandomValues(new Uint8Array(12));
  const ciphertext = await crypto.subtle.encrypt(
    { name: 'AES-GCM', iv },
    key,
    encoder.encode(JSON.stringify(bots)),
  );
  const bytes = new Uint8Array(28 + ciphertext.byteLength);
  bytes.set(salt);
  bytes.set(iv, 16);
  bytes.set(new Uint8Array(ciphertext), 28);
  return btoa(Array.from(bytes, (byte) => String.fromCharCode(byte)).join(''));
}

export type BotVault = Awaited<ReturnType<typeof openVault>>;

export async function openVault(saved: string | null, password: string) {
  const bytes = saved === null ? null : Uint8Array.from(atob(saved), (char) => char.charCodeAt(0));
  let salt = bytes ? bytes.slice(0, 16) : crypto.getRandomValues(new Uint8Array(16));
  let key = await deriveKey(password, salt);
  let bots: SavedBot[] = [];
  if (bytes) {
    try {
      const plaintext = await crypto.subtle.decrypt(
        { name: 'AES-GCM', iv: bytes.slice(16, 28) },
        key,
        bytes.slice(28),
      );
      bots = JSON.parse(new TextDecoder().decode(plaintext));
    } catch {
      throw new Error('Incorrect password or damaged bot data.');
    }
  }

  function commit(encrypted: string) {
    if (localStorage.getItem(vaultKey) !== saved)
      throw new Error('Bot settings changed. Refresh and sign in again.');
    localStorage.setItem(vaultKey, encrypted);
    saved = encrypted;
  }

  async function persist(next: SavedBot[]) {
    commit(await sealBots(next, key, salt));
    bots = next;
  }

  async function changePassword(current: string, next: string) {
    if (next.trim().length < minimumPasswordLength)
      throw new Error(`Use at least ${minimumPasswordLength} characters.`);
    if (current === next) throw new Error('Choose a different new password.');
    await openVault(saved, current);
    const newSalt = crypto.getRandomValues(new Uint8Array(16));
    const newKey = await deriveKey(next, newSalt);
    commit(await sealBots(bots, newKey, newSalt));
    salt = newSalt;
    key = newKey;
  }

  // First sign-in establishes the password even if the user adds no bots yet.
  if (saved === null) await persist([]);
  return {
    get bots() {
      return bots;
    },
    persist,
    changePassword,
  };
}

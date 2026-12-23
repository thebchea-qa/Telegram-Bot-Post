// Public API address only. Secrets belong in Cloudflare Worker settings.
export const api = ['localhost', '127.0.0.1'].includes(location.hostname)
  ? 'http://127.0.0.1:8787'
  : '';

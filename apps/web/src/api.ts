export interface SavedBot {
  id: string;
  name: string;
  isDefault: boolean;
}

export interface AuthStatus {
  needsSetup: boolean;
  username?: string;
}

export class ApiError extends Error {
  readonly status: number;
  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

export async function api<T>(
  path: string,
  init: { method?: string; body?: unknown } = {},
): Promise<T> {
  const headers: Record<string, string> = {};
  let body: BodyInit | undefined;
  if (init.body !== undefined) {
    headers['Content-Type'] = 'application/json';
    body = JSON.stringify(init.body);
  }
  let response: Response;
  try {
    response = await fetch(new URL(`api/${path}`, document.baseURI), {
      method: init.method ?? (body === undefined ? 'GET' : 'POST'),
      headers,
      body,
      credentials: 'same-origin',
      cache: 'no-store',
      redirect: 'error',
      signal: AbortSignal.timeout(20000),
    });
  } catch {
    throw new ApiError('Could not reach the Post Studio server. Check your connection.', 0);
  }
  let data: unknown;
  try {
    data = await response.json();
  } catch {
    throw new ApiError('The server returned an invalid response.', response.status);
  }
  if (!response.ok) {
    const message =
      typeof data === 'object' && data && 'error' in data && typeof data.error === 'string'
        ? data.error
        : `Request failed (${response.status}).`;
    throw new ApiError(message, response.status);
  }
  return data as T;
}

export const authStatus = () => api<AuthStatus>('auth/status');

export const setupAccount = (username: string, password: string) =>
  api<{ username: string }>('auth/setup', { body: { username, password } });

export const login = (username: string, password: string) =>
  api<{ username: string }>('auth/login', { body: { username, password } });

export const logout = () => api<{ ok: true }>('auth/logout', { method: 'POST' });

export const changePassword = (currentPassword: string, newPassword: string) =>
  api<{ ok: true }>('auth/password', { body: { currentPassword, newPassword } });

export const listBots = () => api<SavedBot[]>('bots');

export const createBot = (input: { name: string; token: string; makeDefault: boolean }) =>
  api<SavedBot>('bots', { body: input });

export const updateBot = (id: string, input: { name?: string; token?: string }) =>
  api<SavedBot>(`bots/${encodeURIComponent(id)}`, { method: 'PUT', body: input });

export const deleteBot = (id: string) =>
  api<{ ok: true }>(`bots/${encodeURIComponent(id)}`, { method: 'DELETE' });

export const setDefaultBot = (id: string) =>
  api<{ ok: true }>(`bots/${encodeURIComponent(id)}/default`, { method: 'POST' });

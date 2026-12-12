import type { AuthSession } from './types';

const STORAGE_KEY = 'insurance-mall-auth-v3';

export function readSession(): AuthSession | null {
  try {
    const value = window.localStorage.getItem(STORAGE_KEY);
    const session = value ? (JSON.parse(value) as AuthSession) : null;
    return session?.accessToken ? session : null;
  } catch {
    window.localStorage.removeItem(STORAGE_KEY);
    return null;
  }
}

export function saveSession(session: AuthSession): void {
  window.localStorage.setItem(STORAGE_KEY, JSON.stringify(session));
}

export function clearSession(): void {
  window.localStorage.removeItem(STORAGE_KEY);
}

import type { AuthSession } from './types';

const STORAGE_KEY = 'insurance-mall-auth-v3';
const LEGACY_STORAGE_KEY = 'insurance-mall-auth-v2';

type SessionListener = (session: AuthSession | null) => void;
const listeners = new Set<SessionListener>();

function notifyListeners(session: AuthSession | null): void {
  listeners.forEach((listener) => listener(session));
}

export function subscribeSession(listener: SessionListener): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

export function readSession(): AuthSession | null {
  try {
    window.localStorage.removeItem(LEGACY_STORAGE_KEY);
    const value = window.localStorage.getItem(STORAGE_KEY);
    if (!value) return null;
    const parsed = JSON.parse(value) as Partial<AuthSession>;
    if (!parsed.accessToken || !parsed.user?.id) {
      window.localStorage.removeItem(STORAGE_KEY);
      return null;
    }
    return parsed as AuthSession;
  } catch {
    window.localStorage.removeItem(STORAGE_KEY);
    return null;
  }
}

export function getAccessToken(): string | null {
  return readSession()?.accessToken ?? null;
}

export function saveSession(session: AuthSession): void {
  window.localStorage.setItem(STORAGE_KEY, JSON.stringify(session));
  notifyListeners(session);
}

export function clearSession(): void {
  window.localStorage.removeItem(STORAGE_KEY);
  window.localStorage.removeItem(LEGACY_STORAGE_KEY);
  notifyListeners(null);
}

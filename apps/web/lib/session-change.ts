export const SESSION_CHANGE_STORAGE_KEY = "intentshop.session-change";

export function announceSessionChange() {
  try {
    const nonce = globalThis.crypto?.randomUUID?.() ?? `${Date.now()}-${Math.random()}`;
    window.localStorage.setItem(SESSION_CHANGE_STORAGE_KEY, nonce);
  } catch {
    // Storage may be unavailable; same-tab navigation still revalidates the session.
  }
}

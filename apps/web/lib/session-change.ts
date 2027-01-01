export const SESSION_CHANGE_STORAGE_KEY = "intentshop.session-change";

// Reuse the receiving channel so the sender cannot invalidate its own navigation.
let channel: BroadcastChannel | undefined;
let subscribers = 0;

export function announceSessionChange() {
  try {
    const nonce = globalThis.crypto?.randomUUID?.() ?? `${Date.now()}-${Math.random()}`;
    window.localStorage.setItem(SESSION_CHANGE_STORAGE_KEY, nonce);
  } catch {
    // Storage can be readable but full. Send the same invalidation without persisting it.
    try {
      const sender = channel ?? new BroadcastChannel(SESSION_CHANGE_STORAGE_KEY);
      sender.postMessage("changed");
      if (!channel) sender.close();
    } catch {
      // Navigation still revalidates in browsers without either API.
    }
  }
}

export function onSessionChange(invalidate: () => void) {
  const changed = (event: StorageEvent) => {
    if (event.key === SESSION_CHANGE_STORAGE_KEY || event.key === null) invalidate();
  };
  window.addEventListener("storage", changed);
  let listener: BroadcastChannel | undefined;
  try {
    channel ??= new BroadcastChannel(SESSION_CHANGE_STORAGE_KEY);
    listener = channel;
    listener.addEventListener("message", invalidate);
    subscribers++;
  } catch {
    // The storage listener also works without BroadcastChannel support.
  }
  return () => {
    window.removeEventListener("storage", changed);
    if (!listener) return;
    listener.removeEventListener("message", invalidate);
    listener = undefined;
    subscribers--;
    if (subscribers === 0) {
      channel?.close();
      channel = undefined;
    }
  };
}

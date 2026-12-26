// Talks to the local Python server. Pairs automatically on first use.
export const DEFAULT_API = "http://127.0.0.1:8765";
export const START_CMD = "cd server && python3 -m open_e";

export class OfflineError extends Error {
  constructor() { super("The server's out to lunch."); }
}
export class AuthError extends Error {}

async function apiBase() {
  const { api } = await chrome.storage.local.get("api");
  return api || DEFAULT_API;
}

async function ensureKey(api) {
  const { key } = await chrome.storage.local.get("key");
  if (key) return key;
  let r;
  try { r = await fetch(`${api}/api/pair`); } catch { throw new OfflineError(); }
  if (!r.ok) {
    // The popup and the service worker can race to pair on first run; the loser
    // gets 403, but the winner stores the key a moment later.
    await new Promise((res) => setTimeout(res, 400));
    const again = await chrome.storage.local.get("key");
    if (again.key) return again.key;
    throw new AuthError("Pairing is locked. Run: python3 -m open_e --repair, then reopen this popup.");
  }
  const { secret } = await r.json();
  await chrome.storage.local.set({ key: secret });
  return secret;
}

export async function call(path, { method = "GET", body } = {}) {
  const api = await apiBase();
  const key = await ensureKey(api);
  const headers = { "X-Open-E-Key": key };
  if (body !== undefined) headers["Content-Type"] = "application/json";
  let r;
  try {
    r = await fetch(api + path, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) });
  } catch {
    throw new OfflineError();
  }
  if (r.status === 401) {
    await chrome.storage.local.remove("key");
    throw new AuthError("The saved key was rejected. Run: python3 -m open_e --repair, then reopen.");
  }
  if (!r.ok) {
    const j = await r.json().catch(() => ({}));
    throw new Error(j.error || `Server said ${r.status}`);
  }
  return path.endsWith(".csv") ? r.text() : r.json();
}

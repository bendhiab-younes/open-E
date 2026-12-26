import { call } from "./lib/api.js";
import { inQuiet } from "./lib/format.js";

const ALARM = "poll";

chrome.runtime.onInstalled.addListener(setup);
chrome.runtime.onStartup.addListener(setup);
chrome.alarms.onAlarm.addListener((a) => { if (a.name === ALARM) poll(); });
chrome.runtime.onMessage.addListener((msg) => {
  if (msg === "poll") poll();
  if (msg === "shield") syncShield();
});
chrome.notifications.onClicked.addListener((id) => {
  chrome.tabs.create({ url: chrome.runtime.getURL("dashboard.html") });
  chrome.notifications.clear(id);
});

async function setup() {
  await chrome.alarms.create(ALARM, { periodInMinutes: 0.5 });
  chrome.action.setBadgeBackgroundColor({ color: "#B23A2E" });
  poll();
}

// Block *image* loads of our own pixel in this browser so the sender never counts as an open.
// One rule per base URL ever used (local, every past tunnel address, the current one),
// so older memos stay shielded after you switch modes.
async function syncShield() {
  try {
    const { shield_bases: bases } = await call("/api/mode");
    const existing = await chrome.declarativeNetRequest.getDynamicRules();
    await chrome.declarativeNetRequest.updateDynamicRules({
      removeRuleIds: existing.map((r) => r.id),
      addRules: bases.map((base, i) => ({
        id: i + 1, priority: 1, action: { type: "block" },
        condition: { urlFilter: `|${base}/p/`, resourceTypes: ["image"] },
      })),
    });
    await chrome.storage.local.set({ shieldKey: bases.join("|") });
  } catch { /* server offline; retried on next poll */ }
}

let busy = false;
async function poll() {
  if (busy) return;
  busy = true;
  try {
    const { cursor, quiet, shieldKey } = await chrome.storage.local.get(["cursor", "quiet", "shieldKey"]);
    const quietNow = inQuiet(quiet);
    const params = new URLSearchParams();
    if (cursor != null) params.set("after", cursor);
    if (quietNow) params.set("nudges", "0");
    const r = await call(`/api/events?${params}`);
    await chrome.storage.local.set({ cursor: r.cursor, online: true });
    if (r.shield_key !== shieldKey) await syncShield();
    await bumpBadge(r.events.length);
    if (quietNow) return;
    for (const e of r.events) notifyEvent(e);
    for (const n of r.nudges) {
      notify(`nudge-${n.id}`, "Still nothing from " + n.recipient,
        `“${n.label}” hasn't been opened. Might be time for a follow-up.`);
    }
  } catch {
    await chrome.storage.local.set({ online: false });
  } finally {
    busy = false;
  }
}

function notifyEvent(e) {
  const who = e.recipient || "Someone";
  if (e.kind === "open" && e.ordinal === 69) {
    return notify(`ev-${e.id}`, "That's what she said.", `${who} opened “${e.label}” for the 69th time.`);
  }
  const title = e.kind === "click" ? `${who} clicked a link`
    : e.ordinal > 1 ? `${who} is back (${e.ordinal}×)`
    : `${who} opened your memo`;
  const via = e.verdict === "proxy" ? `${e.client} (via proxy)` : e.client;
  notify(`ev-${e.id}`, title, `“${e.label}” · ${via}`);
}

function notify(id, title, message) {
  chrome.notifications.create(id, { type: "basic", iconUrl: "icons/128.png", title, message, priority: 0 });
}

async function bumpBadge(n) {
  if (!n) return;
  const { unread = 0 } = await chrome.storage.local.get("unread");
  const total = unread + n;
  await chrome.storage.local.set({ unread: total });
  chrome.action.setBadgeText({ text: total > 99 ? "99+" : String(total) });
}

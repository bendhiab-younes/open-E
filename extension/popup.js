import { call, AuthError, START_CMD } from "./lib/api.js";
import { el, ago, status } from "./lib/format.js";

const app = document.getElementById("app");
const statusEl = document.getElementById("status");

const openDashboard = (hash = "") =>
  chrome.tabs.create({ url: chrome.runtime.getURL("dashboard.html") + hash });
document.getElementById("open-ledger").addEventListener("click", () => openDashboard());
document.getElementById("mode-chip").addEventListener("click", () => openDashboard("#settings"));
chrome.action.setBadgeText({ text: "" });
chrome.storage.local.set({ unread: 0 });
chrome.runtime.sendMessage("poll").catch(() => {});

render();

function setStatus(online) {
  statusEl.firstChild.className = "dot " + (online ? "on" : "off");
  statusEl.lastChild.textContent = online ? "On the clock" : "Out to lunch";
}

function setChip(m) {
  const chip = document.getElementById("mode-chip");
  const live = m.mode === "tunnel" && m.state === "ready";
  chip.textContent = m.mode === "local" ? "Local · this computer only"
    : m.state === "ready" ? "Tunnel · live"
    : m.state === "error" ? "Tunnel · needs attention" : "Tunnel · starting…";
  chip.className = "chip mono" + (live ? " live" : m.state === "error" ? " bad" : "");
}

async function render() {
  let trackers, mode;
  try {
    [{ trackers }, mode] = await Promise.all([call("/api/trackers?limit=8"), call("/api/mode")]);
  } catch (e) {
    setStatus(false);
    return app.replaceChildren(offline(e));
  }
  setStatus(true);
  setChip(mode);
  app.replaceChildren(memoForm(), recent(trackers));
  document.getElementById("re").focus();
}

function offline(e) {
  if (e instanceof AuthError) {
    return el("section", { class: "empty" },
      el("p", { class: "empty-title" }, "Corporate won't let us in."),
      el("p", {}, e.message));
  }
  return el("section", { class: "empty" },
    el("img", { class: "art", src: "art/mug.svg", alt: "" }),
    el("p", { class: "empty-title" }, "The server's out to lunch."),
    el("p", { class: "muted" }, "Start it in a terminal, then reopen this popup:"),
    el("code", { class: "mono cmd" }, START_CMD));
}

function field(name, input) {
  return el("label", { class: "field" }, el("span", { class: "eyebrow" }, name), input);
}

function memoForm() {
  const label = el("input", { id: "re", placeholder: "Q3 paper pricing", autocomplete: "off", required: true });
  const to = el("input", { placeholder: "jim@example.com, pam@example.com", class: "mono", autocomplete: "off" });
  const links = el("textarea", { rows: 2, class: "mono", placeholder: "https://… one per line (optional)" });
  const nudge = el("input", { type: "number", min: 1, max: 720, value: 48, class: "mono num", "aria-label": "Nudge after hours" });
  const maxClicks = el("input", { type: "number", min: 1, class: "mono num", placeholder: "∞", "aria-label": "Max clicks" });
  const days = el("input", { type: "number", min: 1, class: "mono num", placeholder: "∞", "aria-label": "Expire after days" });
  const out = el("div", { class: "result", "aria-live": "polite" });
  const submit = el("button", { class: "primary", type: "submit" }, "File memo");

  const form = el("form", {
    class: "memo",
    onsubmit: async (ev) => {
      ev.preventDefault();
      submit.disabled = true;
      const expires = days.value ? Date.now() / 1000 + Number(days.value) * 86400 : null;
      const urls = links.value.split(/\s+/).map((s) => s.trim()).filter(Boolean);
      try {
        const res = await call("/api/trackers", {
          method: "POST",
          body: {
            label: label.value,
            recipients: to.value.split(/[,;\n]+/).map((s) => s.trim()).filter(Boolean),
            links: urls.map((url) => ({
              url, expires_at: expires, max_clicks: maxClicks.value ? Number(maxClicks.value) : null,
            })),
            nudge_after_h: nudge.value ? Number(nudge.value) : null,
          },
        });
        out.replaceChildren(
          el("p", { class: "hint" }, "Paste into the email body, then send. One copy per recipient."),
          ...res.trackers.map(copyRow));
        form.reset();
        nudge.value = 48;
        refreshRecent();
      } catch (e) {
        out.replaceChildren(el("p", { class: "error" }, e.message));
      } finally {
        submit.disabled = false;
      }
    },
  },
    field("Re:", label), field("To:", to), field("Links", links),
    el("details", { class: "fine" },
      el("summary", {}, "Nudge & self-destruct"),
      el("div", { class: "fine-grid" },
        el("label", {}, "Nudge me if unopened after ", nudge, " h"),
        el("label", {}, "Links self-destruct after ", maxClicks, " clicks"),
        el("label", {}, "…or after ", days, " days"))),
    el("div", { class: "actions" }, submit),
    out);
  return form;
}

function copyRow(t) {
  const btn = el("button", {
    type: "button",
    onclick: async () => {
      await navigator.clipboard.write([new ClipboardItem({
        "text/html": new Blob([t.html], { type: "text/html" }),
        "text/plain": new Blob([t.text], { type: "text/plain" }),
      })]);
      btn.textContent = "Copied";
      setTimeout(() => { btn.textContent = "Copy"; }, 1600);
    },
  }, "Copy");
  return el("div", { class: "copy-row" }, el("span", { class: "mono" }, t.recipient), btn);
}

async function refreshRecent() {
  try {
    const { trackers } = await call("/api/trackers?limit=8");
    document.querySelector(".recent, .empty")?.replaceWith(recent(trackers));
  } catch { /* keep what's on screen */ }
}

function recent(trackers) {
  if (!trackers.length) {
    return el("section", { class: "empty" },
      el("img", { class: "art", src: "art/paper.svg", alt: "" }),
      el("p", { class: "empty-title" }, "No memos filed yet."),
      el("p", { class: "muted" }, "File one above. We'll tap you on the shoulder when it's read."));
  }
  return el("section", { class: "recent" },
    el("h2", { class: "eyebrow" }, "Recent"),
    el("ul", {}, trackers.map((t) => {
      const s = status(t);
      return el("li", {},
        el("div", { class: "r-main" },
          el("span", { class: "r-label" }, t.label),
          el("span", { class: "r-to mono" }, t.recipient)),
        el("div", { class: "r-meta" },
          el("span", { class: `pill ${s.key}` }, s.text),
          el("span", { class: "mono muted" }, ago(t.last_seen || t.created_at))));
    })));
}

import { call, AuthError, OfflineError, START_CMD } from "./lib/api.js";
import { el, stamp, status, bucket, DWELL, VERDICT, toTime, toMin } from "./lib/format.js";

const view = document.getElementById("view");
let seenMax = Infinity; // highest event id already rendered; newer ones fade in

window.addEventListener("hashchange", route);
// The service worker bumps `cursor` whenever new events land; refresh the ledger then.
chrome.storage.onChanged.addListener((c) => { if (c.cursor && currentTab() === "ledger") route(); });
route();

function currentTab() { return (location.hash.slice(1) || "ledger").split("/")[0]; }

async function route() {
  const [tab, id] = (location.hash.slice(1) || "ledger").split("/");
  for (const a of document.querySelectorAll("nav a")) {
    if (a.getAttribute("href") === `#${tab}`) a.setAttribute("aria-current", "page");
    else a.removeAttribute("aria-current");
  }
  try {
    if (tab === "dundies") view.replaceChildren(await dundies());
    else if (tab === "settings") view.replaceChildren(await settings());
    else view.replaceChildren(await ledger(id));
  } catch (e) {
    view.replaceChildren(offline(e));
  }
}

function offline(e) {
  if (e instanceof AuthError) {
    return el("section", { class: "empty" }, el("p", { class: "empty-title" }, "Corporate won't let us in."), el("p", {}, e.message));
  }
  if (!(e instanceof OfflineError)) {
    return el("section", { class: "empty" }, el("p", { class: "empty-title" }, "Something jammed the copier."), el("p", { class: "error" }, e.message));
  }
  return el("section", { class: "empty" },
    el("img", { class: "art", src: "art/mug.svg", alt: "" }),
    el("p", { class: "empty-title" }, "The server's out to lunch."),
    el("p", { class: "muted" }, "Start it in a terminal and this page will pick it up:"),
    el("code", { class: "mono cmd" }, START_CMD));
}

// ---- Ledger -----------------------------------------------------------------

async function ledger(id) {
  const { trackers } = await call("/api/trackers?limit=200");
  if (!trackers.length) {
    return el("section", { class: "empty" },
      el("img", { class: "art", src: "art/paper.svg", alt: "" }),
      el("p", { class: "empty-title" }, "The ledger is empty."),
      el("p", { class: "muted" }, "File a memo from the toolbar popup and it shows up here."));
  }
  const sel = id && trackers.some((t) => t.id === id) ? id : trackers[0].id;
  const list = el("ul", { class: "list" }, trackers.map((t) => {
    const s = status(t);
    return el("li", {}, el("a", { href: `#ledger/${t.id}`, "aria-current": t.id === sel ? "true" : null },
      el("span", { class: "l-label" }, t.label),
      el("span", { class: "l-to mono" }, t.recipient, t.stale ? " · tunnel gone" : ""),
      el("span", { class: `pill ${s.key}` }, s.text)));
  }));
  return el("div", { class: "ledger" }, el("aside", {}, list), await detail(sel));
}

async function detail(id) {
  const t = await call(`/api/trackers/${encodeURIComponent(id)}`);
  const facts = [
    ["Opens", t.opens], ["Clicks", t.clicks], ["Readers", t.readers],
    ["Attention", t.best_dwell ? `${DWELL[t.best_dwell]}*` : "—"], ["Robots", t.robots],
  ];
  const archive = async () => {
    await call(`/api/trackers/${t.id}/archive`, { method: "POST", body: {} });
    if (location.hash === "#ledger") route(); else location.hash = "#ledger";
  };
  return el("section", { class: "detail" },
    el("header", {},
      el("span", { class: "eyebrow" }, `Memo · filed ${stamp(t.created_at)}`),
      el("h1", {}, t.label),
      el("p", { class: "mono muted" }, `To: ${t.recipient}`),
      t.forwarded ? el("p", { class: "flag" }, `Someone's passing your memo around: ${t.readers} different readers.`) : null,
      t.stale ? el("p", { class: "flag" }, "Sent through a tunnel that no longer exists. Opens after it closed were not recorded.") : null),
    el("dl", { class: "facts" }, facts.map(([k, v]) =>
      el("div", {}, el("dt", { class: "eyebrow" }, k), el("dd", { class: "mono" }, v)))),
    linksBlock(t),
    timeline(t),
    t.best_dwell ? el("p", { class: "muted block" }, "* Estimated from how long the mail client kept the image loading.") : null,
    el("div", { class: "actions" }, el("button", { class: "ghost", type: "button", onclick: archive }, "Archive")));
}

function linksBlock(t) {
  if (!t.links.length) return null;
  const clicks = (lid) => t.events.filter((e) => e.kind === "click" && e.link_id === lid && e.verdict !== "prefetch").length;
  const revoke = (lid) => async () => { await call(`/api/links/${lid}/revoke`, { method: "POST", body: {} }); route(); };
  return el("section", { class: "block" },
    el("h2", { class: "eyebrow" }, "Links"),
    el("ul", { class: "links" }, t.links.map((l) => el("li", {},
      el("span", { class: "mono link-url", title: l.url }, l.url),
      el("span", { class: "mono muted" },
        `${clicks(l.id)}${l.max_clicks ? "/" + l.max_clicks : ""} clicks`,
        l.expires_at ? ` · dies ${stamp(l.expires_at)}` : ""),
      l.revoked ? el("span", { class: "pill robot" }, "Self-destructed")
        : el("button", { class: "ghost", type: "button", onclick: revoke(l.id) }, "Self-destruct")))));
}

function timeline(t) {
  if (!t.events.length) {
    return el("section", { class: "block empty" },
      el("img", { class: "art", src: "art/beet.svg", alt: "" }),
      el("p", { class: "empty-title" }, "No one's opened it. Not even Toby."),
      el("p", { class: "muted" }, "You'll get a notification the second they do."));
  }
  const linkUrl = (lid) => (t.links.find((l) => l.id === lid) || {}).url || "a link";
  const prevMax = seenMax;
  seenMax = Math.max(...t.events.map((e) => e.id));
  return el("section", { class: "block" },
    el("h2", { class: "eyebrow" }, "Timeline"),
    el("ol", { class: "timeline" }, t.events.map((e) => {
      const robot = e.verdict === "prefetch";
      const what = robot ? VERDICT.prefetch + (e.kind === "click" ? " (link scanner)" : "")
        : e.kind === "click" ? `Clicked ${linkUrl(e.link_id)}` : VERDICT[e.verdict];
      const cls = [robot ? "robot" : "", e.id > prevMax ? "fresh" : ""].join(" ").trim() || null;
      return el("li", { class: cls },
        el("time", { class: "mono", datetime: new Date(e.ts * 1000).toISOString() }, stamp(e.ts)),
        el("span", {}, what),
        el("span", { class: "mono muted" }, [e.client, e.device].filter((x) => x && x !== "unknown" && x !== "Unknown").join(" · ")),
        e.dwell_ms != null && e.verdict === "human"
          ? el("span", { class: "mono muted" }, `${DWELL[bucket(e.dwell_ms)]} · ~${Math.round(e.dwell_ms / 1000)}s`)
          : el("span", {}));
    })));
}

// ---- Dundies ----------------------------------------------------------------

async function dundies() {
  const { leaderboard, awards } = await call("/api/awards");
  const head = el("header", {}, el("span", { class: "eyebrow" }, "Last 7 days"), el("h1", {}, "The Dundies"),
    el("img", { class: "art", src: "art/trophy.svg", alt: "" }));
  if (!leaderboard.length) {
    return el("section", { class: "dundies" }, head,
      el("div", { class: "empty" },
        el("p", { class: "empty-title" }, "The ceremony is postponed."),
        el("p", { class: "muted" }, "Nobody engaged with a memo this week.")));
  }
  return el("section", { class: "dundies" }, head,
    el("ul", { class: "awards" }, awards.map((a) =>
      el("li", {}, el("span", { class: "eyebrow" }, a.title), el("span", { class: "award-who" }, a.recipient)))),
    el("table", { class: "board mono" },
      el("thead", {}, el("tr", {}, ["#", "Recipient", "Opens", "Clicks", "Score"].map((h) => el("th", { scope: "col" }, h)))),
      el("tbody", {}, leaderboard.map((b, i) => el("tr", {},
        el("td", {}, i + 1), el("td", {}, b.recipient), el("td", {}, b.opens), el("td", {}, b.clicks), el("td", {}, b.score))))));
}

// ---- Settings ---------------------------------------------------------------

const MODES = [
  ["local", "Local", "Free, no account. Tracks opens on this computer only. Good for trying it out."],
  ["tunnel", "Tunnel", "Free Cloudflare quick tunnel, no account. Reaches real recipients while this computer is on. The address changes on every restart, so earlier emails stop tracking."],
  ["relay", "Relay", "A permanent address that keeps working while your computer is off. Coming in v1.1."],
];

async function settings() {
  let m = await call("/api/mode");
  const { quiet } = await chrome.storage.local.get("quiet");
  const status = el("div", { class: "mode-status", "aria-live": "polite" });
  const msg = el("p", { class: "muted", "aria-live": "polite" });
  const base = el("input", {
    class: "mono", placeholder: "http://203.0.113.7:8765", spellcheck: "false",
    value: m.custom_base_url || "", disabled: m.mode !== "local",
  });

  const paint = (next) => {
    m = next;
    base.disabled = next.mode !== "local";
    status.className = "mode-status " + (next.state === "error" ? "error" : "muted");
    status.replaceChildren(
      el("span", { class: "mono" },
        next.mode === "tunnel" && next.state === "ready" ? `Tunnel up at ${next.base_url}`
          : next.state === "starting" ? "Starting the tunnel…" : next.detail));
    // replaceChildren(null) would print the word "null", so append conditionally.
    if (next.install_cmd) status.append(el("code", { class: "mono cmd" }, next.install_cmd));
  };
  const refreshShield = () => chrome.runtime.sendMessage("shield").catch(() => {});
  const watch = async () => { // keep polling while the tunnel comes up
    for (let i = 0; i < 40 && status.isConnected && m.state === "starting"; i++) {
      await new Promise((r) => setTimeout(r, 1500));
      try { paint(await call("/api/mode")); } catch { return; }
    }
    refreshShield();
  };
  const choose = async (mode) => {
    try {
      paint(await call("/api/mode", { method: "POST", body: { mode } }));
      refreshShield();
      watch();
    } catch (e) {
      msg.className = "error";
      msg.textContent = e.message;
    }
  };

  const radios = MODES.map(([value, name, blurb]) =>
    el("label", { class: "mode" + (value === "relay" ? " off" : "") },
      el("input", {
        type: "radio", name: "mode", value, checked: m.mode === value,
        disabled: value === "relay", onchange: () => choose(value),
      }),
      el("span", {}, el("strong", {}, name), el("small", {}, blurb))));
  paint(m);
  if (m.state === "starting") watch();

  const qOn = el("input", { type: "checkbox", checked: !!quiet });
  const qStart = el("input", { type: "time", value: toTime(quiet ? quiet.start : 1320), "aria-label": "Quiet from" });
  const qEnd = el("input", { type: "time", value: toTime(quiet ? quiet.end : 480), "aria-label": "Quiet until" });

  const save = async () => {
    try {
      if (m.mode === "local") {
        await call("/api/settings", { method: "POST", body: { public_base_url: base.value } });
        paint(await call("/api/mode"));
      }
      await chrome.storage.local.set({ quiet: qOn.checked ? { start: toMin(qStart.value), end: toMin(qEnd.value) } : null });
      refreshShield();
      msg.className = "muted";
      msg.textContent = "Saved. Dwight would approve.";
    } catch (e) {
      msg.className = "error";
      msg.textContent = e.message;
    }
  };
  const exportCsv = async () => {
    const csv = await call("/api/export.csv");
    const a = el("a", { href: URL.createObjectURL(new Blob([csv], { type: "text/csv" })), download: "open_e.csv" });
    a.click();
    URL.revokeObjectURL(a.href);
  };

  return el("section", { class: "settings" },
    el("header", {}, el("span", { class: "eyebrow" }, "Administration"), el("h1", {}, "Settings")),
    el("fieldset", { class: "field" },
      el("legend", { class: "eyebrow" }, "Reachability"),
      el("div", { class: "modes" }, radios),
      status,
      el("small", {}, "Switching only changes where new memos point. Emails you already sent keep their original address.")),
    el("details", { class: "adv" },
      el("summary", { class: "eyebrow" }, "Advanced: your own address"),
      el("label", { class: "field" },
        "Custom public address (Local mode only)", base,
        el("small", {}, "Use this if you run your own tunnel or port forward. Leave empty for localhost."))),
    el("label", { class: "check" }, qOn, "Quiet hours from", qStart, "to", qEnd),
    el("div", { class: "actions" },
      el("button", { class: "primary", type: "button", onclick: save }, "Save"),
      el("button", { type: "button", onclick: exportCsv }, "Export CSV")),
    msg);
}

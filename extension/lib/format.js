// Small DOM + formatting helpers shared by popup, dashboard and service worker.

export function el(tag, attrs = {}, ...kids) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v == null || v === false) continue;
    if (k.startsWith("on")) n.addEventListener(k.slice(2), v);
    else if (k === "class") n.className = v;
    else n.setAttribute(k, v === true ? "" : v);
  }
  for (const k of kids.flat(Infinity)) {
    if (k == null || k === false) continue;
    n.append(k.nodeType ? k : String(k));
  }
  return n;
}

export function ago(ts) {
  const s = Math.max(0, Date.now() / 1000 - ts);
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)}m ago`;
  if (s < 86400) return `${Math.floor(s / 3600)}h ago`;
  return `${Math.floor(s / 86400)}d ago`;
}

export function stamp(ts) {
  return new Date(ts * 1000).toLocaleString([], {
    month: "short", day: "numeric", hour: "2-digit", minute: "2-digit",
  });
}

export function status(t) {
  if (t.clicks) return { key: "clicked", text: `Clicked ×${t.clicks}` };
  if (t.opens) return { key: "opened", text: `Opened ×${t.opens}` };
  if (t.robots) return { key: "robot", text: "Robot only" };
  return { key: "sent", text: "Unopened" };
}

export function bucket(ms) {
  return ms < 3000 ? "glanced" : ms < 15000 ? "read" : "studied";
}

export const DWELL = { glanced: "Glanced", read: "Read", studied: "Studied" };
export const VERDICT = { human: "Opened", proxy: "Opened via proxy", prefetch: "Touched by a robot" };

// quiet = { start: minutes, end: minutes } | null; windows may wrap midnight.
export function inQuiet(quiet, d = new Date()) {
  if (!quiet) return false;
  const m = d.getHours() * 60 + d.getMinutes();
  return quiet.start <= quiet.end ? m >= quiet.start && m < quiet.end
                                  : m >= quiet.start || m < quiet.end;
}

export const toTime = (min) =>
  `${String(Math.floor(min / 60)).padStart(2, "0")}:${String(min % 60).padStart(2, "0")}`;
export const toMin = (hhmm) => { const [h, m] = hhmm.split(":").map(Number); return h * 60 + m; };

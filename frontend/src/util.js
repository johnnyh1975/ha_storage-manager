// Pure helpers of the panel, without lit, so they can be tested in Node.
//
import { number } from "./format.js";

// how long an undo file is kept (undo.KEEP_DAYS)
export const UNDO_DAYS = 14;

export const TM_COLORS = ["#4f9bd9", "#f0a04b", "#5db36b", "#d9667a", "#9a7bd1", "#3fb7b0", "#c2b74a", "#8d99a6"];

// WCAG contrast of two #rrggbb colours
export function contrast(a, b) {
  const lum = (hex) => {
    const c = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255);
    const [r, g, bl] = c.map((v) => (v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4));
    return 0.2126 * r + 0.7152 * g + 0.0722 * bl;
  };
  const [hi, lo] = [lum(a), lum(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
}

// the text colour that reads best on a filled area
export function readableOn(fill) {
  return contrast(fill, "#ffffff") >= contrast(fill, "#1f1f1f") ? "#ffffff" : "#1f1f1f";
}

// squarified treemap (Bruls et al.): rows of rectangles with good aspect ratios
export function squarify(items, x, y, w, h) {
  const total = items.reduce((a, i) => a + i.v, 0);
  if (!total || !items.length) return [];
  const scale = (w * h) / total;
  const nodes = items.map((i) => ({ ...i, a: i.v * scale }));
  const out = [];
  let rect = { x, y, w, h };
  let row = [];
  const worst = (r, side) => {
    const s = r.reduce((a, n) => a + n.a, 0);
    const max = Math.max(...r.map((n) => n.a));
    const min = Math.min(...r.map((n) => n.a));
    return Math.max((side * side * max) / (s * s), (s * s) / (side * side * min));
  };
  const layout = (r) => {
    const s = r.reduce((a, n) => a + n.a, 0);
    if (rect.w >= rect.h) {
      const cw = s / rect.h;
      let cy = rect.y;
      for (const n of r) { const nh = n.a / cw; out.push({ ...n, x: rect.x, y: cy, w: cw, h: nh }); cy += nh; }
      rect = { x: rect.x + cw, y: rect.y, w: rect.w - cw, h: rect.h };
    } else {
      const ch = s / rect.w;
      let cx = rect.x;
      for (const n of r) { const nw = n.a / ch; out.push({ ...n, x: cx, y: rect.y, w: nw, h: ch }); cx += nw; }
      rect = { x: rect.x, y: rect.y + ch, w: rect.w, h: rect.h - ch };
    }
  };
  for (const n of nodes) {
    const side = Math.min(rect.w, rect.h);
    if (!row.length || worst([...row, n], side) <= worst(row, side)) row.push(n);
    else { layout(row); row = [n]; }
  }
  if (row.length) layout(row);
  return out;
}

export function rate(rows24h, t, lang) {
  // not measured: n/a; measured and nothing written in the last day: a dash
  if (rows24h === null || rows24h === undefined) return t("value_unavailable");
  if (!rows24h) return "–";
  const interval = 86400 / rows24h;
  if (interval < 60) return t("rate_seconds", { n: Math.max(1, Math.round(interval)) });
  if (interval < 3600) return t("rate_minutes", { n: Math.round(interval / 60) });
  return t("rate_per_day", { n: number(rows24h, lang) });
}

/** The answer was lost because the connection to Home Assistant dropped.
 * home-assistant-js-websocket rejects with ERR_CONNECTION_LOST (3): as the
 * bare number when nothing is connected, and as a failed result message
 * ({type: "result", success: false, error: {code: 3, message: "Connection
 * lost"}}) for a command whose answer the dropped socket took with it. */
export function connectionLost(err) {
  const inner = err?.error ?? err;
  return inner === 3 || inner?.code === 3 || /connection lost/i.test(String(inner?.message || ""));
}

/** Home Assistant answers, but Storage Manager is not there yet: it is still
 * starting after a restart (its commands unknown, or its entry not loaded). */
export function notReady(err) {
  const inner = err?.error ?? err;
  return inner?.code === "unknown_command" || /not[ _]loaded/i.test(String(inner?.message || ""));
}

/** Name a reference from something switched off (usage "inactive"). */
export function inactiveName(t, hass, ref) {
  if (ref.type === "helper") return t("inactive_helper", { title: ref.title, domain: ref.domain });
  const name = hass?.states?.[ref.id]?.attributes?.friendly_name;
  // without a name the id says what it is: "automation automation.x" would say it twice
  return name ? t(`inactive_${ref.type}`, { name }) : ref.id;
}

/** How a program outside Home Assistant uses an entity (usage "outside"). */
export function outsideText(t, ref) {
  const app = ref.where ? `${ref.app} (${ref.where})` : ref.app;
  return t(`detail_outside_${ref.reads}`, { app });
}

/** The sentences of a text (the whole text where the browser cannot split it). */
export function sentences(text, lang) {
  if (typeof Intl === "undefined" || typeof Intl.Segmenter !== "function") return [text];
  return [...new Intl.Segmenter(lang, { granularity: "sentence" }).segment(text)].map((s) => s.segment);
}

// how many things changed for the restart: a setting counts once, not as its old and new value
export const changeCount = (items) => new Set((items || []).map((item) => String(item).split("=")[0])).size;

/** Whether a Home Assistant version is older than year.month. An unknown one counts as new. */
export function before(version, year, month) {
  const [y, m] = String(version || "").split(".").map(Number);
  return y > 0 && (y < year || (y === year && m < month));
}

/**
 * The address of a Home Assistant page in the version that runs.
 *
 * The pages of apps moved from /hassio/addon/ to /config/app/ in 2026.2.
 * An unknown version counts as new.
 */
export function pagePath(path, version) {
  return before(version, 2026, 2) ? path.replace(/^\/config\/app\//, "/hassio/addon/") : path;
}

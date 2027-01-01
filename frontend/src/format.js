const UNITS = ["B", "KB", "MB", "GB", "TB"];
const UNITS_FR = ["o", "Ko", "Mo", "Go", "To"];

// What a value that is not known reads as: the panel sets it to the
// language's "n/a" (value_unavailable). Never 0, never empty.
let unavailable = "–";
export function setUnavailable(text) {
  unavailable = text || "–";
}

// Home Assistant's own profile settings: 12 or 24 hours, its time zone
let hour12;
let timeZone;
export function setTimeSettings(locale, config) {
  const format = locale?.time_format;
  hour12 = format === "12" ? true : format === "24" ? false : undefined;
  // "server": the time zone of Home Assistant, else the browser's
  timeZone = locale?.time_zone === "server" && config?.time_zone ? config.time_zone : undefined;
}
const missing = (value) => value === null || value === undefined || Number.isNaN(value);

// whether times are written with AM/PM (the profile's choice, else the language's)
export function uses12h(lang = "en") {
  return !!new Intl.DateTimeFormat(lang, { hour: "numeric", hour12 }).resolvedOptions().hour12;
}

// an hour of the day as the person reads times: "07:00" or "7:00 AM"
export function hourClock(hour, lang = "en", minute = 0) {
  const at = new Date(Date.UTC(2000, 0, 1, hour, minute));
  return new Intl.DateTimeFormat(lang, { hour: uses12h(lang) ? "numeric" : "2-digit", minute: "2-digit", hour12, timeZone: "UTC" }).format(at);
}

// a moment as weekday, day and hour (in the panel's time zone, or the one given)
export function dayHour(ts, lang = "en", zone = timeZone) {
  return new Intl.DateTimeFormat(lang, {
    weekday: "short", day: "numeric", month: "short", hour: "numeric", minute: "2-digit", hour12, timeZone: zone,
  }).format(new Date(ts * 1000));
}

// "YYYY-MM-DDTHH:MM" of a moment, in the time zone the panel shows times in
// (a datetime-local field has no zone of its own)
export function wallClock(ts) {
  const parts = Object.fromEntries(
    new Intl.DateTimeFormat("en-CA", {
      timeZone, year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hourCycle: "h23",
    }).formatToParts(new Date(ts * 1000)).map((p) => [p.type, p.value])
  );
  return `${parts.year}-${parts.month}-${parts.day}T${parts.hour}:${parts.minute}`;
}

// the moment a "YYYY-MM-DDTHH:MM" means in that time zone
export function fromWallClock(text) {
  const asUtc = (value) => {
    const m = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})/.exec(value);
    return m ? Date.UTC(+m[1], +m[2] - 1, +m[3], +m[4], +m[5]) / 1000 : NaN;
  };
  const wanted = asUtc(String(text));
  if (Number.isNaN(wanted)) return NaN;
  // the zone's offset a day before and a day after: one of them holds,
  // or both (the hour that comes twice in autumn: the first one), or none
  // (the hour skipped in spring: the time it becomes, one hour later)
  const offset = (ts) => asUtc(wallClock(ts)) - ts;
  const before = wanted - offset(wanted - 86400);
  const after = wanted - offset(wanted + 86400);
  if (asUtc(wallClock(before)) === wanted) return before;
  if (asUtc(wallClock(after)) === wanted) return after;
  return Math.max(before, after);
}

export function bytes(value, lang = "en") {
  if (missing(value)) return unavailable;
  let v = Math.abs(value);
  let i = 0;
  while (v >= 1024 && i < UNITS.length - 1) {
    v /= 1024;
    i += 1;
  }
  const digits = v >= 100 || i === 0 ? 0 : v >= 10 ? 1 : 2;
  const num = new Intl.NumberFormat(lang, { maximumFractionDigits: digits }).format(v);
  // French writes octets: o, Ko, Mo, Go
  const units = String(lang).toLowerCase().startsWith("fr") ? UNITS_FR : UNITS;
  return `${value < 0 ? "−" : ""}${num} ${units[i]}`;
}

export function number(value, lang = "en") {
  if (missing(value)) return unavailable;
  return new Intl.NumberFormat(lang).format(value);
}

export function percent(value, lang = "en") {
  if (missing(value)) return unavailable;
  return new Intl.NumberFormat(lang, { style: "percent", maximumFractionDigits: 0 }).format(value);
}

export function relativeTime(ts, t, lang = "en") {
  if (!ts) return t("never");
  const seconds = Math.round(Date.now() / 1000 - ts);
  if (seconds < 60) return t("just_now");
  const rtf = new Intl.RelativeTimeFormat(lang, { numeric: "auto" });
  /** @type {[number, Intl.RelativeTimeFormatUnit][]} */
  const steps = [
    [60, "second"],
    [60, "minute"],
    [24, "hour"],
    [7, "day"],
    [4.35, "week"],
    [12, "month"],
    [Number.POSITIVE_INFINITY, "year"],
  ];
  let value = seconds;
  for (const [size, unit] of steps) {
    if (Math.abs(value) < size) return rtf.format(-Math.round(value), unit);
    value /= size;
  }
  return "";
}

/** The day alone, written like in dateTime(): the year in full, in English the month by its name. */
export function dateOnly(value, lang = "en") {
  if (!value) return unavailable;
  const d = typeof value === "number" ? new Date(value * 1000) : new Date(value);
  return new Intl.DateTimeFormat(lang, { dateStyle: "medium", timeZone }).format(d);
}

/** The day an instant falls on, to tell days apart. */
export function dayKey(value) {
  return new Intl.DateTimeFormat("en-CA", { dateStyle: "short", timeZone }).format(new Date(value));
}

/** "Today", "Yesterday", "23 December", with the year when it is another one. */
export function dayTitle(value, lang = "en", now = Date.now()) {
  const ago = Math.round((Date.parse(dayKey(now)) - Date.parse(dayKey(value))) / 86400000);
  if (ago === 0 || ago === 1) {
    const text = new Intl.RelativeTimeFormat(lang, { numeric: "auto" }).format(-ago, "day");
    return text.charAt(0).toLocaleUpperCase(lang) + text.slice(1);
  }
  const year = dayKey(now).slice(0, 4) === dayKey(value).slice(0, 4) ? undefined : "numeric";
  return new Intl.DateTimeFormat(lang, { day: "numeric", month: "long", year, timeZone }).format(new Date(value));
}

/** Names as a sentence lists them: "a, b and c". */
export function list(names, lang = "en") {
  return new Intl.ListFormat(lang, { type: "conjunction" }).format(names);
}

/** The time alone, where the day is said already. */
export function clock(value, lang = "en") {
  return new Intl.DateTimeFormat(lang, { timeStyle: "short", hour12, timeZone }).format(new Date(value * 1000));
}

export function dateTime(value, lang = "en", seconds = false) {
  if (!value) return unavailable;
  const d = typeof value === "number" ? new Date(value * 1000) : new Date(value);
  return new Intl.DateTimeFormat(lang, { dateStyle: "medium", timeStyle: seconds ? "medium" : "short", hour12, timeZone }).format(d);
}

/** From this many entities a deletion asks to type the count. */
export const TYPED_FROM = 25;

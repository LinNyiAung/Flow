// The letters in a person's round avatar. One rule for every page: the panel's people lists, person pages, admin
// avatars, the activity log and the tester chips all use these.

/**
 * Two letters, upper case: the first letters of the first two words ("Lin Nyi Aung" -> "LN"), or the first two letters
 * of a single word ("Su" -> "SU"). "?" for nothing.
 */
export const initials = (text) => {
  const words = String(text ?? '').trim().split(/\s+/).filter(Boolean);
  if (words.length === 0) return '?';
  const letters = words.length === 1
    ? Array.from(words[0]).slice(0, 2)
    : words.slice(0, 2).map((w) => Array.from(w)[0]);
  return letters.join('').toUpperCase();
};

/** The same, from the start of an email: "lin.nyi@x.com" -> "LN", "lin@x.com" -> "LI". Only the part before the @ counts. */
export const emailInitials = (email) =>
  initials(String(email ?? '').split('@')[0].split(/[^\p{L}\p{M}\p{N}]+/u).join(' '));

/** A person's letters from their name, or from their email when they have no name. */
export const personInitials = (name, email) => (String(name ?? '').trim() ? initials(name) : emailInitials(email));

// ─── Tags ─────────────────────────────────────────────────────────────────────
export const TAG_TONES = ['jade', 'gold', 'blue', 'red', 'grey'];

/** The Badge tone for a tag's tone; anything unknown is grey. */
export const tagTone = (tone) => (TAG_TONES.includes(tone) ? tone : 'grey');

/** "1 person", "12,480 people". */
export const peopleCount = (n) => {
  const count = Number(n) || 0;
  return count === 1 ? '1 person' : `${count.toLocaleString('en-US')} people`;
};

// ─── Trial days and "Fix it" ──────────────────────────────────────────────────
const DAY_MS = 24 * 60 * 60 * 1000;
const MINUTE_MS = 60 * 1000;
const STUCK_AFTER_MINUTES = 5;   // the server releases a report only after this long

/** The trial end when `days` are added to `iso` (the server adds whole days to the old end). */
export const trialEndAfter = (iso, days) => new Date(new Date(iso).getTime() + Number(days) * DAY_MS);

/** Whole minutes from `iso` to `now` (0 when it is in the future or not a date). */
export const minutesSince = (iso, now = Date.now()) => {
  const t = new Date(iso).getTime();
  if (!Number.isFinite(t)) return 0;
  return Math.max(0, Math.floor((now - t) / MINUTE_MS));
};

/** True when the person's oldest pending report has waited long enough for "Release it" to work. */
export const canReleaseStuck = (fix, now = Date.now()) =>
  !!fix?.stuck_report_since && minutesSince(fix.stuck_report_since, now) >= STUCK_AFTER_MINUTES;

/** True unless the once-a-day limit on "Write it again" is still running. */
export const canRegenerate = (fix, now = Date.now()) => {
  const after = fix?.insight_regenerate_after;
  if (!after) return true;
  const t = new Date(after).getTime();
  return !Number.isFinite(t) || t <= now;
};

/** True while `iso` (a trial's end) is still ahead. */
export const trialRunning = (iso, now = Date.now()) => {
  const t = iso ? new Date(iso).getTime() : NaN;
  return Number.isFinite(t) && t > now;
};

/** "1 minute", "6 minutes". */
export const minutesText = (n) => `${n} ${n === 1 ? 'minute' : 'minutes'}`;

// ─── The Users list: filters, ticking several people, bulk results, CSV ───────
export const MAX_BULK = 100;           // the most people one bulk action takes (the server refuses more)
export const MAX_EXPORT_ROWS = 10000;  // the most rows the CSV holds; the server then sends `X-Truncated: 1`

/** The columns of the CSV, in the server's order (backend/users_csv.py COLUMNS). */
export const EXPORT_COLUMNS = [
  'Name', 'Email', 'Plan', 'Plan ends', 'Trial ends', 'Language', 'Currency', 'Joined', 'Last active',
  'Transactions', 'Tags', 'Suspended',
];

/** The filters the list, the count and the CSV all read, as query params (empty ones left out). */
export const listFilterParams = (f = {}) => {
  const out = {};
  ['search', 'subscription_type', 'status', 'tag', 'group'].forEach((key) => {
    const value = typeof f[key] === 'string' ? f[key].trim() : f[key];
    if (value) out[key] = value;
  });
  return out;
};

/** "3 selected". */
export const selectedText = (n) => `${n} selected`;

/** "Send to 1 person", "Send to 12 people": the count a bulk pop-up repeats on its button. */
export const toPeople = (verb, n) => `${verb} ${peopleCount(n)}`;

/** The toast after a bulk action: "Done for 10 people. 2 not changed." / "Nothing changed." */
export const bulkResultText = ({ done = [], failed = [] } = {}) => {
  if (done.length === 0) return 'Nothing changed.';
  const base = `Done for ${peopleCount(done.length)}.`;
  return failed.length ? `${base} ${failed.length} not changed.` : base;
};

/**
 * The failed people of a bulk action grouped by reason, so the pop-up can say who was skipped and why:
 * [{ reason, text, people: [name, ...] }] in the order the reasons first appear. `text` is the plain-English refusal
 * for a known code, else the server's own message for the first person with it. `refusalText` comes from refusals.js
 * (passed in so this file stays free of imports); `namesById` maps an id to the name shown in the list.
 */
export const groupFailures = (failed = [], namesById = {}, refusalText = (code, fallback) => fallback) => {
  const groups = [];
  failed.forEach((item) => {
    const reason = item.reason || 'error';
    let group = groups.find((g) => g.reason === reason);
    if (!group) {
      group = { reason, text: refusalText(reason, item.message || 'Something went wrong for this person.'), people: [] };
      groups.push(group);
    }
    group.people.push(namesById[item.id] || item.id);
  });
  return groups;
};

/** The file name from a Content-Disposition header (`attachment; filename="x.csv"`), else `fallback`. */
export const filenameFromDisposition = (header, fallback) => {
  const match = /filename\*?=(?:UTF-8'')?"?([^";]+)"?/i.exec(header || '');
  if (!match) return fallback;
  try {
    const name = decodeURIComponent(match[1].trim());
    return /[\\/]/.test(name) ? fallback : name || fallback;
  } catch {
    return fallback;
  }
};

const yangonDateKey = (date) => new Intl.DateTimeFormat('en-CA', {
  timeZone: 'Asia/Yangon', year: 'numeric', month: '2-digit', day: '2-digit',
}).format(date);

/** The name the server gives the CSV ("toe-pwar-users-2026-12-19.csv", Yangon date); used when the header is missing. */
export const csvFallbackName = (now = Date.now()) => `toe-pwar-users-${yangonDateKey(new Date(now))}.csv`;

/** Tomorrow's date in Yangon as YYYY-MM-DD: the first day a bulk gift may end (the server needs a day after today). */
export const yangonTomorrow = (now = Date.now()) => yangonDateKey(new Date(now + DAY_MS));

const PLAN_NAMES = { free: 'Free', plus: 'Plus', pro: 'Pro' };

/**
 * What the list is filtered by, as lines for the export pop-up: ['Search: "ko"', 'Plan: Plus', 'Suspended only',
 * 'Tag: VIP', 'Saved group: Plus soon']. `tagsById` maps a tag id to { name }; `groupNames` maps a group id to its name. No filters gives [] (the pop-up then says "No filters: everyone").
 */
export const exportFilterLines = (filters = {}, tagsById = {}, groupNames = {}) => {
  const f = listFilterParams(filters);
  const lines = [];
  if (f.search) lines.push(`Search: "${f.search}"`);
  if (f.subscription_type) lines.push(`Plan: ${PLAN_NAMES[f.subscription_type] || f.subscription_type}`);
  if (f.status === 'suspended') lines.push('Suspended only');
  else if (f.status === 'active') lines.push('Not suspended only');
  if (f.tag) lines.push(`Tag: ${tagsById[f.tag]?.name || f.tag}`);
  if (f.group) lines.push(`Saved group: ${groupNames[f.group] || 'Deleted group'}`);
  return lines;
};

/** A list of tags as a lookup by id: { vip: { id, name, tone }, ... }. */
export const tagsById = (tags = []) => Object.fromEntries(tags.map((t) => [t.id, t]));

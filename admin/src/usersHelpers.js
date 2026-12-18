// Small pure helpers for the Users list and the person's page: count line, plan-ended note, plurals, long dates.
import { fmtCount } from './overviewHelpers';
import { fmtDay, fmtRelativeDay } from './yangonTime';

const MONTHS_LONG = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];
const DAY_MS = 24 * 60 * 60 * 1000;

/** "1 goal", "12 goals", "1,284 transactions". `many` defaults to `one` + "s". */
export const plural = (n, one, many = `${one}s`) => `${fmtCount(n)} ${Number(n) === 1 ? one : many}`;

// How each sort reads in the count line: [wide screens, phones].
const SORT_TEXT = {
  newest: ['newest joined', 'newest first'],
  oldest: ['oldest joined', 'oldest first'],
  last_active: ['last active', 'last active'],
  ai_cost: ['AI cost this month', 'highest AI cost'],
};

/**
 * The line under the filters. `total` (everyone) counts only when nothing filters the list (`filtered` false) and it is
 * a real number; otherwise the line says how many are shown and nothing else.
 *   full:  "Showing 10 of 12,480 people · Sorted by newest joined"      short (phones): "10 of 12,480 · newest first"
 */
export const usersCountLine = ({ shown, total, filtered, sort }) => {
  const known = !filtered && total !== null && total !== undefined && Number.isFinite(Number(total));
  const [wide, narrow] = SORT_TEXT[sort] || SORT_TEXT.newest;
  const shownText = fmtCount(shown);
  const noun = known || Number(shown) !== 1 ? 'people' : 'person';
  return {
    shown: shownText,
    rest: known ? ` of ${fmtCount(total)} ${noun}` : ` ${noun}`,
    sorted: `Sorted by ${wide}`,
    short: `${shownText}${known ? ` of ${fmtCount(total)}` : ''} · ${narrow}`,
  };
};

const day = (value, now) => {
  const text = fmtRelativeDay(value, now);
  return /^(Today|Yesterday)$/.test(text) ? text.toLowerCase() : text;
};

/** "Plus ended 2 Dec" for someone whose paid plan has run out and who is back on Free; '' for anyone else. */
export const planEndedNote = (user, label, now = new Date()) => {
  if (user.effective_plan !== 'free' || !user.subscription_type || user.subscription_type === 'free') return '';
  const when = user.subscription_expires_at ? day(user.subscription_expires_at, now) : '';
  return `${label(user.subscription_type)} ended${when && when !== '—' ? ` ${when}` : ''}`;
};

/** "Active today", "Active yesterday", "Active 16 Dec"; '' when they never were. */
export const activeText = (lastActive, now = new Date()) => {
  const when = day(lastActive, now);
  return when === '—' ? '' : `Active ${when}`;
};

/** "AI cost (Dec, UTC)": the month name of the current UTC month, as the server counts it. */
export const aiCostHeading = (now = new Date()) => `AI cost (${MONTHS_LONG[now.getUTCMonth()].slice(0, 3)}, UTC)`;

/** The current UTC month in full ("December") and the first day of the next one ("1 January"). */
export const utcMonthName = (now = new Date()) => MONTHS_LONG[now.getUTCMonth()];
export const nextMonthFirst = (now = new Date()) => `1 ${MONTHS_LONG[(now.getUTCMonth() + 1) % 12]}`;

const longDay = new Intl.DateTimeFormat('en-GB', { timeZone: 'Asia/Yangon', day: 'numeric', month: 'long', year: 'numeric' });
/** "3 March 2027" in Yangon time; "—" when there is no date. */
export const fmtLongDay = (value) => {
  if (value === null || value === undefined || value === '') return '—';
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return '—';
  const p = Object.fromEntries(longDay.formatToParts(d).map((x) => [x.type, x.value]));
  return `${p.day} ${p.month} ${p.year}`;
};

/** Whole days from `now` to `iso`, rounded up, never below 0. */
export const daysLeft = (iso, now = new Date()) => Math.max(0, Math.ceil((new Date(iso).getTime() - now.getTime()) / DAY_MS));

/** The plan card's subtitle: "Pro until 3 March 2027 · 75 days left", "Plus ended 2 December 2026 · Now on the Free plan", "Free user". */
export const planSubtitle = (user, label, now = new Date()) => {
  if (user.subscription_type === 'free') return 'Free user';
  if (!user.subscription_expires_at) return '';
  const effective = user.effective_plan ?? user.subscription_type;
  if (user.subscription_type !== 'free' && effective === 'free') {
    return `${label(user.subscription_type)} ended ${fmtLongDay(user.subscription_expires_at)} · Now on the Free plan`;
  }
  const left = daysLeft(user.subscription_expires_at, now);
  return `${label(user.subscription_type)} until ${fmtLongDay(user.subscription_expires_at)} · ${left} ${left === 1 ? 'day' : 'days'} left`;
};

/** "3 Mar" and "2026" for the Joined stat (both "—" / null when there is no date). */
export const joinedParts = (value) => {
  const text = fmtDay(value);
  if (text === '—') return { value: '—', note: null };
  const i = text.lastIndexOf(' ');
  return { value: text.slice(0, i), note: text.slice(i + 1) };
};

/** How long a plan period lasted, from its start to its end: "3 months", "1 year", "20 days"; "No end" when open. */
export const periodLength = (startIso, endIso) => {
  if (!endIso) return 'No end';
  const days = Math.max(0, Math.round((new Date(endIso).getTime() - new Date(startIso).getTime()) / DAY_MS));
  const months = Math.round(days / 30.4375);
  if (months >= 12 && months % 12 === 0) return plural(months / 12, 'year');
  if (months >= 1) return plural(months, 'month');
  return plural(days, 'day');
};

const LANGUAGES = { my: 'Myanmar', en: 'English' };
/** "Myanmar" / "English" for the language code; the code itself in capitals for another one; '' when missing. */
export const languageName = (code) => {
  const key = String(code || '').toLowerCase();
  return LANGUAGES[key] || key.toUpperCase();
};

/** "Myanmar kyat (Ks)" for a currency of the server's list; its code in capitals when it has no name. */
export const currencyLabel = (c) => {
  if (!c) return '';
  const code = String(c.code || '').toUpperCase();
  if (!c.name) return code;
  return c.symbol ? `${c.name} (${c.symbol})` : c.name;
};

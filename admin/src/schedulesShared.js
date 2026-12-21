// Pure helpers for scheduled plan changes on the Plans page. The server (plan_schedules*.py) sends each schedule as
// { id, name, items: [{ key, value }], before: { key: value } | null, starts_at, ends_at, last_day, has_price, status,
// error, ... }. status: scheduled | running | done (started, no end) | ended | cancelled | missed | failed. A schedule's start
// is a Yangon date and time; its optional end is a LAST DAY, which runs through that Yangon day (it ends at 00:00 Yangon
// the next day). Times show on the Yangon calendar.
import { fmtDay, fmtDayMonth, dayKey } from './yangonTime';
import { touchesPrice } from './changesShared';
import { actionErrorMessage } from './refusals';

const DAY_MS = 86400000;
const MIN_LEAD_MS = 60000;
const MAX_AHEAD_DAYS = 366;
const NAME_MAX = 60;
const OFFSET = '+06:30';   // Yangon
const PLAN_NAMES = { free: 'Free', plus: 'Plus', pro: 'Pro' };
const FIELD_NAMES = {
  cost_cap_usd: 'AI cost cap', price_monthly_mmk: 'monthly', price_yearly_mmk: 'yearly',
  family_max_members: 'family members limit', family_max_placeholders: 'family placeholders limit',
};

// ─── Dates ────────────────────────────────────────────────────────────────────
/** "2027-04-01" and "18:45" (default "00:00") as the ISO time the server wants: "2027-04-01T18:45:00+06:30". */
export const yangonStartIso = (dateText, timeText = '00:00') => `${dateText}T${timeText || '00:00'}:00${OFFSET}`;

/** The moment a schedule with this last day ends: 00:00 Yangon the next day, as a Date. */
export const lastDayEnd = (lastDay) => new Date(new Date(`${lastDay}T00:00:00${OFFSET}`).getTime() + DAY_MS);

/** A date text ("2027-04-01") `n` days later, as a date text. */
export const addDays = (dateText, n) => {
  const [y, m, d] = dateText.split('-').map(Number);
  return new Date(Date.UTC(y, m - 1, d + n)).toISOString().slice(0, 10);
};

/** The latest last day the server accepts for a start day (366 days after it). */
export const maxLastDay = (startDay) => addDays(startDay, MAX_AHEAD_DAYS);

const dayNumber = (dateText) => {
  const [y, m, d] = dateText.split('-').map(Number);
  return Date.UTC(y, m - 1, d) / DAY_MS;
};

/** "30 Apr": the last day a schedule with this end runs (the Yangon day before its end). */
const lastDayText = (endsAt) => fmtDayMonth(new Date(new Date(endsAt).getTime() - DAY_MS));

// ─── Words for fields and values (the same as the Activity log) ───────────────
/** "Pro monthly", "Plus AI cost cap", "Pro chat advanced". */
export const scheduleFieldLabel = (key) => {
  const parts = String(key).split('.');
  const plan = PLAN_NAMES[parts[0]] ?? parts[0];
  if (parts.length === 3) return `${plan} ${parts[2].replace(/_/g, ' ')}`;
  return `${plan} ${FIELD_NAMES[parts[parts.length - 1]] ?? parts[parts.length - 1]}`;
};

const isPriceKey = (key) => /\.price_(monthly|yearly)_mmk$/.test(key);

/** A value as people read it: "7,500 Ks", "no price", "600 a month", "Locked", "5 USD". */
const valueText = (key, value) => {
  if (isPriceKey(key)) return Number.isInteger(value) ? `${value.toLocaleString('en-US')} Ks` : 'no price';
  if (key.endsWith('.cost_cap_usd')) return typeof value === 'number' ? `${value} USD` : String(value);
  if (value && typeof value === 'object') {
    if (value.mode === 'counted') return `${value.quota} a ${value.period}`;
    return value.mode === 'locked' ? 'Locked' : value.mode === 'included' ? 'Included' : String(value.mode);
  }
  return String(value);
};

/** The old value in front of an arrow: a price drops its "Ks" (the new value carries it). */
const fromText = (key, value) => (isPriceKey(key) && Number.isInteger(value) ? value.toLocaleString('en-US') : valueText(key, value));

// ─── The form's words (before a schedule exists) ──────────────────────────────
const lowerFirst = (s) => (/^[A-Z][a-z]/.test(s) ? s.charAt(0).toLowerCase() + s.slice(1) : s);
const kyat = (text) => (text === '' || text === '—' ? null : `${Number(text).toLocaleString('en-US')}`);

/** The Plans form's changes (plansDiff: { group, label, from, to, key }) as { label, from, to } for scheduleSentence; prices in kyat. */
export const sentenceChanges = (changes) => (changes ?? []).map((c) => {
  const label = `${c.group} ${lowerFirst(String(c.label).replace(/ \(MMK\)$/, ''))}`;
  if (c.key && isPriceKey(c.key)) {
    const from = kyat(c.from);
    const to = kyat(c.to);
    return { label, from: from ?? 'no price', to: to === null ? 'no price' : `${to} Ks` };
  }
  return { label, from: c.from, to: c.to };
});

/** "Pro monthly 9,000 → 7,500 Ks, from 1 Apr to 30 Apr." (no last day: "..., from 1 Apr."; '' with no changes). Days are date texts. */
export const scheduleSentence = (changes, startDay, lastDay) => {
  if (!changes || changes.length === 0) return '';
  const what = changes.map((c) => `${c.label} ${c.from} \u2192 ${c.to}`).join('; ');
  const from = startDay ? `, from ${fmtDayMonth(yangonStartIso(startDay))}` : '';
  const to = startDay && lastDay ? ` to ${fmtDayMonth(yangonStartIso(lastDay))}` : '';
  return `${what}${from}${to}.`;
};

/**
 * What stops a schedule before it is sent, in the server's words (the server still decides). `start` is the ISO time from
 * yangonStartIso ('' when no day is picked), `lastDay` a date text or ''. [] when all is well.
 */
export const scheduleProblems = ({ start, lastDay, name }, now = new Date()) => {
  const out = [];
  const trimmed = String(name ?? '').trim();
  if (!trimmed) out.push("The name can't be empty");
  else if (trimmed.length > NAME_MAX) out.push(`The name can be at most ${NAME_MAX} characters`);
  const startAt = start ? new Date(start) : null;
  if (!startAt || Number.isNaN(startAt.getTime())) {
    out.push('Pick the day it starts');
    return out;
  }
  if (startAt.getTime() < now.getTime() + MIN_LEAD_MS) out.push('The start must be at least a minute from now');
  else if (startAt.getTime() > now.getTime() + MAX_AHEAD_DAYS * DAY_MS) out.push(`The start can be at most ${MAX_AHEAD_DAYS} days from now`);
  if (lastDay) {
    const diff = dayNumber(lastDay) - dayNumber(dayKey(startAt));
    if (diff < 0) out.push("The last day can't be before the day it starts");
    else if (diff > MAX_AHEAD_DAYS) out.push(`The last day can be at most ${MAX_AHEAD_DAYS} days after the start`);
  }
  return out;
};

/** Whether the form has an edit that can't be scheduled: a contact text (it has no per-plan key). */
export const hasUnschedulable = (changes) => (changes ?? []).some((c) => !c.key);

/** What to show for a refused schedule action: an overlap names the other schedule; the rest as every other refusal. */
export const scheduleErrorText = (err, fallback = 'Something went wrong') => {
  const detail = err && typeof err === 'object' ? err.detail : null;
  if (detail && typeof detail === 'object' && detail.code === 'schedule_overlap' && detail.with) {
    return `\u201c${detail.with}\u201d changes the same setting at the same time. Pick other dates or cancel it first.`;
  }
  // These two say more than our short sentence (what can be scheduled, and to save contact changes directly).
  if (detail && typeof detail === 'object' && (detail.code === 'no_changes' || detail.code === 'not_schedulable')
    && typeof detail.message === 'string' && detail.message) return detail.message;
  return actionErrorMessage(err, fallback);
};

// ─── Who may do what (money) ──────────────────────────────────────────────────
/** Whether change items (each with the server's `key`) include a plan price. Decided by key, never by a label. */
export const hasPriceChange = (changes) => touchesPrice(changes);

/** Scheduling a price needs a super admin. */
export const canSchedulePrice = (role) => role === 'super_admin';

/** Whether this role sees Cancel or End now on a schedule: an admin or super admin, and a price needs a super admin. */
export const canManageSchedule = (schedule, role) => (schedule?.has_price ? role === 'super_admin' : role === 'admin' || role === 'super_admin');

// ─── Rows ─────────────────────────────────────────────────────────────────────
/** "Pro monthly 9,000 → 7,500 Ks; Plus chat 600 a month": the old value shows once the schedule has started. */
const itemsText = (s) => (s.items ?? []).map((it) => {
  const was = s.before && Object.prototype.hasOwnProperty.call(s.before, it.key) ? `${fromText(it.key, s.before[it.key])} \u2192 ` : '';
  return `${scheduleFieldLabel(it.key)} ${was}${valueText(it.key, it.value)}`;
}).join('; ');

/** "Starts 1 Apr 2027 · Thingyan offer: Pro monthly 9,000 → 7,500 Ks, ends 30 Apr". */
export const scheduleRowText = (s) => {
  const end = s.ends_at ? `, ends ${lastDayText(s.ends_at)}` : '';
  return `Starts ${fmtDay(s.starts_at)} \u00b7 ${s.name}: ${itemsText(s)}${end}`;
};

/** How a schedule stands, in words, with the reason when something went wrong. `now` is for tests. */
export const statusText = (s, now = new Date()) => {
  switch (s.status) {
    case 'scheduled':
      if (new Date(s.starts_at).getTime() <= now.getTime()) return s.error ? String(s.error) : 'Starting soon';   // the server's reason is already a sentence ("Waiting for ...")
      return 'Scheduled';
    case 'running':
      if (s.error) {
        // The server's reason starts "Didn't end by itself: ..." and ends with a full stop; the words here replace both.
        const why = String(s.error).replace(/^Didn't end by itself:\s*/i, '').replace(/\.\s*$/, '');
        if (s.ends_at && new Date(s.ends_at).getTime() <= now.getTime()) {
          return `Couldn't put the old values back: ${why}. It tries again every minute.`;
        }
        const until = s.ends_at ? `after ${lastDayText(s.ends_at)}` : 'later';
        return `End now didn't work: ${why}. It still ends by itself ${until}, or try End now again.`;
      }
      return s.ends_at ? `Running until ${lastDayText(s.ends_at)}` : 'Running';
    case 'done': return 'Started';
    case 'ended': return 'Ended';
    case 'cancelled': return 'Cancelled';
    case 'missed':
      // A start that waited keeps its waiting sentence as the reason; without one the server was simply not running.
      if (s.error) return `Missed. ${String(s.error).replace(/\.\s*$/, '')}, and its last day passed first, so nothing changed.`;
      return "Missed. The server wasn't running between its start and its end, so nothing changed.";
    case 'failed': return s.error || "Didn't start";
    default: return String(s.status ?? '');
  }
};

/** The opening sentences of the Schedule dialog, for 1 change or many. */
export const scheduleIntroText = (count) => (count === 1
  ? 'Pick when the change starts. You can also end it on a date, and the value in force when it starts comes back then, unless someone changes it by hand in the meantime. A value changed by hand keeps what it was set to.'
  : `Pick when the ${count} changes start. You can also end them on a date, and the values in force when they start come back then, except fields someone changes by hand in the meantime. Those keep their value.`);

/** The Badge tone for a schedule: red when something went wrong, jade while running. */
export const statusTone = (s) => {
  if (s.status === 'failed' || s.status === 'missed' || (s.status === 'running' && s.error)) return 'red';
  if (s.status === 'running') return 'jade';
  if (s.status === 'scheduled') return s.error ? 'gold' : 'blue';
  if (s.status === 'ended' || s.status === 'done') return 'jade';
  return 'grey';
};

const nameList = (labels) => (labels.length < 2 ? labels.join('') : `${labels.slice(0, -1).join(', ')} and ${labels[labels.length - 1]}`);

/**
 * Said before a hand save: a changed field (by key) that a RUNNING schedule has put in place won't go back by itself at
 * the end. '' when no such field is edited.
 */
export const handEditWarning = (changes, schedules) => {
  const keys = new Set((changes ?? []).map((c) => c.key).filter(Boolean));
  if (keys.size === 0) return '';
  const lines = [];
  for (const s of schedules ?? []) {
    if (s.status !== 'running') continue;
    const hit = (s.items ?? []).filter((it) => keys.has(it.key)).map((it) => scheduleFieldLabel(it.key));
    if (hit.length === 0) continue;
    const until = s.ends_at ? ` (until ${lastDayText(s.ends_at)})` : '';
    const many = hit.length > 1;
    lines.push(`${nameList(hit)} ${many ? 'are' : 'is'} part of \u201c${s.name}\u201d${until}. If you save, ${many ? "they won't go back by themselves" : "it won't go back by itself"}.`);
  }
  return lines.join(' ');
};

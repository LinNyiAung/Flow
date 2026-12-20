// Pure helpers for the Renewals & conversion page: status badges, the words for days left and months paid, the stat
// cards, the trial-to-paid rows, the reminder rows and the paid-people chart. Dates are Yangon dates (the server sends
// them already cut at Yangon midnight; the lists format instants through yangonTime.js).
import { fmtKs } from './api';
import { monthShort } from './moneyFigures';
import { pctText } from './growthShared';

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

const num = (v) => Number(v) || 0;
const plural = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`;
const isNumber = (v) => typeof v === 'number' && Number.isFinite(v);

const STATUS = {
  asked_upgrade: { label: 'Asked for Pro', tone: 'blue' },
  asked_renew: { label: 'Asked to renew', tone: 'jade' },
  reminded_last: { label: 'Last-day reminder sent', tone: 'gold' },
  reminded: { label: 'Reminder sent', tone: 'gold' },
  none: { label: 'No reminder yet', tone: 'grey' },
};

/** The badge for an ending plan's status: { label, tone }. An unknown status reads as no reminder. */
export const statusBadge = (status) => STATUS[status] || STATUS.none;

/** The rows already shown plus a newly loaded page, leaving out any person already in the list (paging can repeat a row). */
export const appendUnique = (items, more) => {
  const seen = new Set((items || []).map((r) => r.user_id));
  return [...(items || []), ...(more || []).filter((r) => !seen.has(r.user_id))];
};

/** "Today", "1 day", "3 days". */
export const leftText = (days) => {
  const n = num(days);
  return n <= 0 ? 'Today' : plural(n, 'day');
};

/** "Paid 6 months", "Paid 1 month", "No payments recorded". */
export const paidBeforeText = (months) => {
  const n = num(months);
  return n > 0 ? `Paid ${plural(n, 'month')}` : 'No payments recorded';
};

/** "23 paid plans", "1 paid plan"; with kyat (a number from the server, super admins only) the estimate follows. */
export const endingSubtitle = (total, monthlyMmk) => {
  const n = num(total);
  const base = `${n.toLocaleString('en-US')} paid plan${n === 1 ? '' : 's'}`;
  return isNumber(monthlyMmk) ? `${base} \u00b7 about ${fmtKs(monthlyMmk)} a month if none renew` : base;
};

/** "57 in the last 30 days are back on Free". */
export const lapsedSubtitle = (total) => {
  const n = num(total);
  return `${n.toLocaleString('en-US')} in the last 30 days ${n === 1 ? 'is' : 'are'} back on Free`;
};

/** The renewal-rate card: { value: '71%', sub }; no plans up for renewal (or all still waiting) gives a dash. */
export const renewalStat = (renewal, monthName, graceDays = 14) => {
  const due = num(renewal?.due);
  if (due === 0) return { value: '\u2014', sub: `No plans ended in ${monthName}` };
  const waiting = num(renewal?.waiting);
  let sub = `Of plans that ended in ${monthName}`;
  if (waiting > 0) sub += ` \u00b7 ${waiting.toLocaleString('en-US')} still in the ${graceDays} days' grace`;
  const rate = renewal?.rate;
  return { value: rate === null || rate === undefined ? '\u2014' : pctText(rate), sub };
};

/** "Up from 7.8% the 3 months before", "Down from ...", "Same as the 3 months before"; '' when either rate is missing. */
export const trialStatSub = (t, prevRate) => {
  const cur = t?.rate;
  if (cur === null || cur === undefined || prevRate === null || prevRate === undefined) return '';
  const a = pctText(cur);
  const b = pctText(prevRate);
  if (a === b) return 'Same as the 3 months before';
  return `${cur > prevRate ? 'Up' : 'Down'} from ${b} the 3 months before`;
};

const ratio = (a, b) => (num(b) > 0 ? num(a) / num(b) : null);

/** The four Trial to paid rows for FunnelBars: { id, label, count, share (of those who joined), sub }. */
export const trialRows = (t, trialDays) => {
  const joined = num(t?.joined);
  const asked = num(t?.asked);
  const paidSub = [];
  if (asked > 0) paidSub.push(`${pctText(num(t?.paid_after_asking) / asked)} of people who asked`);
  const running = num(t?.trials_running);
  if (running > 0) paidSub.push(`${running.toLocaleString('en-US')} ${running === 1 ? 'trial' : 'trials'} still running`);
  return [
    { id: 'joined', label: 'Joined', count: joined, share: joined > 0 ? 1 : null, sub: '' },
    {
      id: 'trial', label: 'Claimed the free trial', count: num(t?.trial), share: ratio(t?.trial, joined),
      sub: isNumber(trialDays) ? `Trial is ${trialDays} days of Plus` : '',
    },
    {
      id: 'asked', label: 'Asked to upgrade', count: asked, share: ratio(asked, joined),
      sub: 'Sent an upgrade request from the app',
    },
    { id: 'paid', label: 'Paid for Plus or Pro', count: num(t?.paid), share: ratio(t?.paid, joined), sub: paidSub.join('; ') },
  ];
};

/** "2026-09-01", "2026-11-30" -> "1 Sep \u2013 30 Nov". */
export const periodText = (from, to) => {
  const part = (iso) => {
    const [, m, d] = String(iso || '').split('-').map(Number);
    return m && d ? `${d} ${MONTHS[m - 1]}` : '\u2014';
  };
  return `${part(from)} \u2013 ${part(to)}`;
};

const REMINDER_KINDS = [
  { kind: 'soon', label: 'Ending soon' },
  { kind: 'last', label: 'Last day' },
  { kind: 'none', label: 'No reminder' },
];

/** The reminders table: one row per kind { kind, label, when, sent, renewed, rate }; rate = renewed / (renewed + lapsed). */
export const reminderRows = (rem) => {
  const rows = Array.isArray(rem?.rows) ? rem.rows : [];
  const soonDays = Number(rem?.ends_soon_days);
  return REMINDER_KINDS.map(({ kind, label }) => {
    const row = rows.find((r) => r.kind === kind) || {};
    let when = '\u2014';
    if (kind === 'soon' && soonDays > 0) when = `${plural(soonDays, 'day')} before`;
    else if (kind === 'last') when = '1 day before';
    return {
      kind,
      label,
      when,
      sent: num(row.sent),
      renewed: num(row.renewed),
      rate: pctText(ratio(row.renewed, num(row.renewed) + num(row.lapsed))),
    };
  });
};

/** The chart's months: { month, label: 'Nov', plus, pro, empty (no count: before the plan history), soFar }. */
export const paidChartMonths = (paid) => {
  const months = Array.isArray(paid?.months) ? paid.months : [];
  return months.map((m) => ({
    month: m.month,
    label: monthShort(m.month),
    plus: m.plus ?? null,
    pro: m.pro ?? null,
    empty: m.plus === null || m.plus === undefined,
    soFar: Boolean(m.so_far),
  }));
};

/** A round top for a count axis: 2, 4, 8, 10, 20, 40, 80, 100, ... (never below 2, so the middle tick is whole). */
export const countAxisTop = (max) => {
  const m = Math.max(0, num(max));
  if (m <= 2) return 2;
  const unit = 10 ** Math.floor(Math.log10(m));
  const n = m / unit;
  const step = n <= 1 ? 1 : n <= 2 ? 2 : n <= 4 ? 4 : n <= 8 ? 8 : 10;
  return Math.max(2, step * unit);
};

/**
 * "The plan history began on 16 Dec 2026; earlier months aren't known." '' with no history date, or (when the chart's
 * months are given) when none of them is empty.
 */
export const historyNote = (iso, months) => {
  const [y, m, d] = String(iso || '').split('-').map(Number);
  if (!y || !m || !d) return '';
  if (Array.isArray(months) && !months.some((x) => x.empty)) return '';
  return `The plan history began on ${d} ${MONTHS[m - 1]} ${y}; earlier months aren't known.`;
};

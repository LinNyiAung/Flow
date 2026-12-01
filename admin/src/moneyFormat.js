// Small formatting helpers for the Money tab. Months travel as 'YYYY-MM' and show as "Nov 2026"; every month and day
// is worked out in Asia/Yangon, never in the browser's time zone.
import { ApiError, errorMessage } from './api';

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
const ZONE = 'Asia/Yangon';

/** "$1,234.50" */
export const fmtUsd = (n) =>
  `$${(Number(n) || 0).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;

/** "2026-11" -> "Nov 2026" */
export const monthText = (ym) => {
  const [y, m] = String(ym).split('-').map(Number);
  return `${MONTHS[m - 1] ?? '?'} ${y}`;
};

/** "2026-11" plus n months. */
export const shiftMonth = (ym, n) => {
  const [y, m] = ym.split('-').map(Number);
  const i = y * 12 + (m - 1) + n;
  return `${Math.floor(i / 12)}-${String((i % 12) + 1).padStart(2, '0')}`;
};

/** This month in Asia/Yangon, as 'YYYY-MM'. */
export const currentMonth = () => {
  const parts = new Intl.DateTimeFormat('en-US', { timeZone: ZONE, year: 'numeric', month: '2-digit' }).formatToParts(new Date());
  const get = (type) => parts.find((p) => p.type === type)?.value;
  return `${get('year')}-${get('month')}`;
};

/** Months from `back` before this one to `forward` after it, newest first. */
export const monthOptions = (back = 24, forward = 1) => {
  const now = currentMonth();
  const list = [];
  for (let n = forward; n >= -back; n -= 1) list.push(shiftMonth(now, n));
  return list;
};

/** An ISO date-time as "1 Nov 2026", in Asia/Yangon. */
export const dayText = (iso) => {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '';
  return new Intl.DateTimeFormat('en-GB', { timeZone: ZONE, day: 'numeric', month: 'short', year: 'numeric' }).format(d);
};

/** The person column: the stored email; "(deleted account)" after it when the account is gone. */
export const personText = (p) => {
  const gone = !p.user_id;
  // A deleted account's estimated row may carry the placeholder "deleted user": show just "deleted account" then.
  const email = gone && p.user_email === 'deleted user' ? '' : p.user_email || '';
  return { email, gone };
};

/** { text, cls } of the source badge. A typed 0 is "Free". */
export const sourceBadge = (p) => {
  if (p.source === 'entered' && p.amount_mmk === 0) return { text: 'Free', cls: 'bg-slate-500/15 text-slate-300' };
  if (p.source === 'entered') return { text: 'Typed', cls: 'bg-blue-500/15 text-blue-300' };
  if (p.source === 'list_price') return { text: 'List price', cls: 'bg-emerald-500/15 text-emerald-300' };
  return { text: 'Estimated', cls: 'bg-amber-500/15 text-amber-300' };
};

export const ONLY_SUPER = 'Only super admins can see money.';

/** A load error as text: a 403 says who may see money. */
export const moneyError = (err, fallback) =>
  (err instanceof ApiError && err.status === 403 ? ONLY_SUPER : errorMessage(err, fallback));

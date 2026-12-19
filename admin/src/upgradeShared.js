const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
const DAY_MS = 86400000;

/** A date input value ('2027-03-18') as "18 Mar 2027"; '' when it is not a date. No time zone is involved. */
export const fmtInputDay = (value) => {
  const [y, m, d] = String(value ?? '').split('-').map(Number);
  if (!y || !m || !d || m > 12) return '';
  return `${d} ${MONTHS[m - 1]} ${y}`;
};

/** `date` moved forward by whole calendar months; a day that does not exist there lands on the month's last day. */
export const addMonths = (date, months) => {
  const out = new Date(date.getTime());
  const day = out.getDate();
  out.setDate(1);
  out.setMonth(out.getMonth() + months);
  const last = new Date(out.getFullYear(), out.getMonth() + 1, 0).getDate();
  out.setDate(Math.min(day, last));
  return out;
};

/**
 * Where the quick buttons count from: the plan's current end for a renewal, otherwise now. The server's one-click end
 * date is that base plus 30 days (monthly) or 365 days (yearly), so taking the period off again gives the base back.
 */
export const grantBase = (item, now = new Date()) => {
  const until = item?.grant_until ? new Date(item.grant_until) : null;
  if (!until || Number.isNaN(until.getTime())) return now;
  const base = new Date(until.getTime() - (item.billing === 'year' ? 365 : 30) * DAY_MS);
  return base.getTime() > now.getTime() ? base : now;
};

export const GRANT_CHIPS = [
  { months: 1, label: '1 month' },
  { months: 3, label: '3 months' },
  { months: 12, label: '1 year' },
];

/** The text inside curly quotes, or '' when there is no note. */
export const quotedNote = (note) => {
  const text = String(note ?? '').trim();
  return text ? `\u201C${text}\u201D` : '';
};

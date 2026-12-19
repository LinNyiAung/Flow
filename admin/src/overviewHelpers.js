// Small pure helpers for the Overview page: plan mix, the KPI sub-lines and the sign-ups chart's numbers.
import { fmtCount } from './numbers';
import { fmtDayMonth } from './yangonTime';

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

const num = (v) => (Number.isFinite(Number(v)) ? Number(v) : 0);

/** A share as text: "91%", "6.8%", "0%". Ten or more is a whole number, under ten keeps one decimal (".0" dropped). */
export const fmtPct = (p) => {
  const v = num(p);
  if (v >= 10) return `${Math.round(v)}%`;
  return `${Number(v.toFixed(1))}%`;
};

/**
 * The plan mix: [{ key, label, count, pct, width }] for Free, Plus and Pro.
 * `pct` is the share (0-100) shown as text, `width` the bar segment's width in percent. With nobody at all
 * every share and width is 0 (never a division by zero) and the bar stays empty.
 */
export const planMix = ({ free, plus, pro }) => {
  const rows = [
    { key: 'free', label: 'Free', count: Math.max(0, num(free)), tone: 'bg-chart-3' },
    { key: 'plus', label: 'Plus', count: Math.max(0, num(plus)), tone: 'bg-chart-2' },
    { key: 'pro', label: 'Pro', count: Math.max(0, num(pro)), tone: 'bg-chart-1' },
  ];
  const total = rows.reduce((sum, r) => sum + r.count, 0);
  return rows.map((r) => {
    const pct = total > 0 ? (r.count / total) * 100 : 0;
    return { ...r, pct, width: pct };
  });
};

/** "34% of all users · 1,302 today"; with no users at all just "N today". */
export const activeSubLine = (active7, totalUsers, activeToday) => {
  const today = `${fmtCount(activeToday)} today`;
  const total = num(totalUsers);
  if (total <= 0) return today;
  return `${fmtPct((num(active7) / total) * 100)} of all users · ${today}`;
};

/** "About $0.044 per active user"; null (leave it out) when the cost is missing or nobody was active. */
export const costPerUserLine = (costUsd, activeUsers) => {
  if (costUsd == null || costUsd === '' || !Number.isFinite(Number(costUsd))) return null;
  const active = num(activeUsers);
  if (active <= 0) return null;
  const per = Number(costUsd) / active;
  const text = per > 0 && per < 0.001 ? per.toFixed(4) : per.toFixed(3);
  return `About $${text} per active user`;
};

/**
 * The note under "AI cost this month": where the month starts on the Yangon clock, then the cost per active user when
 * there is one ("Since 1 Dec, Yangon time · About $0.044 per active user"). The Users list counts the UTC month, so the
 * two can differ by a few hours at the month's edges.
 */
export const aiCostNote = (costUsd, activeUsers, now = new Date()) =>
  [`Since ${fmtDayMonth(yangonMonthStartIso(now))}, Yangon time`, costPerUserLine(costUsd, activeUsers)].filter(Boolean).join(' · ');

/** The start of the current month on the Yangon clock (UTC+6:30, no daylight saving) as an ISO time. */
export const yangonMonthStartIso = (now = new Date()) => {
  const OFFSET = 6.5 * 3600000;
  const shifted = new Date(now.getTime() + OFFSET);
  return new Date(Date.UTC(shifted.getUTCFullYear(), shifted.getUTCMonth(), 1) - OFFSET).toISOString();
};

/** "Plus 842 · Pro 284". */
export const paidSubLine = (plus, pro) => `Plus ${fmtCount(plus)} · Pro ${fmtCount(pro)}`;

/** "318 joined in the last 30 days". */
export const joinedSubLine = (count, days = 30) => `${fmtCount(count)} joined in the last ${days} days`;

/** The last `n` items of a list (all of it when it is shorter). */
export const lastN = (list, n) => (Array.isArray(list) ? list.slice(Math.max(0, list.length - n)) : []);

/** The `n` items just before the last `n` (the period before). Empty when the list is too short. */
export const beforeLastN = (list, n) => {
  if (!Array.isArray(list) || list.length < 2 * n) return [];
  return list.slice(list.length - 2 * n, list.length - n);
};

export const sumCounts = (list) => (list || []).reduce((sum, p) => sum + num(p.count), 0);

/**
 * The window to draw. `data` is a trends answer ({ days, signups, active, signups_total, signups_prev_total, ... }),
 * `range` is 7, 30 or 90 days. The server answers 30 or 90 days, so 7 days is the last 7 bars of the 30-day answer.
 * Returns { items, total, prevTotal, days } for the chosen series ('signups' | 'active').
 * `total` / `prevTotal` are null where the data cannot say (for example people active in the last 7 days).
 */
export const chartWindow = (data, series, range, active7 = null) => {
  const all = (data && data[series]) || [];
  if (range === 7) {
    const items = lastN(all, 7);
    if (series === 'signups') {
      const prev = beforeLastN(all, 7);
      return { items, total: sumCounts(items), prevTotal: prev.length === 7 ? sumCounts(prev) : null, days: 7 };
    }
    // Active people are counted as distinct people, so a 7-day figure is not the sum of the daily ones.
    return { items, total: active7 == null ? null : num(active7), prevTotal: null, days: 7 };
  }
  const totalKey = series === 'signups' ? 'signups_total' : 'active_total';
  const prevKey = series === 'signups' ? 'signups_prev_total' : 'active_prev_total';
  return {
    items: all,
    total: data && data[totalKey] != null ? num(data[totalKey]) : null,
    prevTotal: data && data[prevKey] != null ? num(data[prevKey]) : null,
    days: data && data.days ? data.days : range,   // the answer's own length, even while the next one loads
  };
};

/**
 * "Last 30 days · 318 in total, up from 271 the 30 days before". `totalText` follows the count ("in total").
 * The comparison is left out when there is nothing to compare with.
 */
export const chartSubtitle = ({ days, total, prevTotal, totalText }) => {
  const head = `Last ${days} days`;
  if (total == null) return head;
  const main = `${head} · ${fmtCount(total)} ${totalText}`;
  if (prevTotal == null) return main;
  const before = `the ${days} days before`;
  if (total > prevTotal) return `${main}, up from ${fmtCount(prevTotal)} ${before}`;
  if (total < prevTotal) return `${main}, down from ${fmtCount(prevTotal)} ${before}`;
  return `${main}, the same as ${before}`;
};

/** The top of the y-axis: an even whole number of at least 4 that holds `max`, so the middle tick is whole too. */
export const niceMax = (max) => {
  const m = num(max);
  if (m <= 4) return 4;
  const mag = 10 ** Math.floor(Math.log10(m));
  for (const k of [1, 1.2, 1.6, 2, 2.4, 3, 4, 5, 6, 8, 10]) {
    const top = k * mag;
    if (top >= m && Number.isInteger(top) && top % 2 === 0) return top;
  }
  return Math.ceil(m / 2) * 2;
};

/** "2026-12-01" -> "1 Dec" (with the year when it is not `year`), without a Date, so no time zone can shift it. */
export const fmtIsoDay = (iso, year) => {
  const [y, m, d] = String(iso).split('-').map(Number);
  if (!y || !m || !d) return '—';
  return `${d} ${MONTHS[m - 1]}${y === year ? '' : ` ${y}`}`;
};

/** The three labels under the chart: first day, middle day and "Today" (the last bar). Fewer bars, fewer labels. */
export const axisLabels = (items, year) => {
  if (!items.length) return [];
  const first = fmtIsoDay(items[0].date, year);
  if (items.length === 1) return ['Today'];
  if (items.length < 4) return [first, 'Today'];
  return [first, fmtIsoDay(items[Math.floor(items.length / 2)].date, year), 'Today'];
};

/** The text a screen reader gets for the whole chart: "Sign-ups per day for the last 30 days, between 4 and 17 a day, 14 today." */
export const chartAriaLabel = (title, items) => {
  if (!items.length) return `${title}: no data.`;
  const counts = items.map((p) => num(p.count));
  const lo = Math.min(...counts);
  const hi = Math.max(...counts);
  const range = lo === hi ? `${fmtCount(hi)} a day` : `between ${fmtCount(lo)} and ${fmtCount(hi)} a day`;
  return `${title} for the last ${items.length} days, ${range}, ${fmtCount(counts[counts.length - 1])} today.`;
};

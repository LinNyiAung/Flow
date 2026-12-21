// Pure helpers for the Money page: the "Last 12 months" card summed from the months list, the chart scale, and the
// words that depend on the figures. No React here, so they are easy to test.

import { fmtUsd } from './numbers';
import { fmtDayMonth } from './yangonTime';

const MONTH_NAMES = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];
const MONTH_SHORT = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

const num = (v) => Number(v) || 0;

/** "2026-12" -> "December" ('' when the month is not valid). */
export const monthName = (ym) => MONTH_NAMES[Number(String(ym).split('-')[1]) - 1] ?? '';

/** "2026-12" -> "Dec" ('' when the month is not valid). */
export const monthShort = (ym) => MONTH_SHORT[Number(String(ym).split('-')[1]) - 1] ?? '';

/** "2026-12" -> "1 Dec 2026": a month's rate starts on its first day. */
export const monthStartText = (ym) => {
  const [y, m] = String(ym).split('-').map(Number);
  return MONTH_SHORT[m - 1] && y ? `1 ${MONTH_SHORT[m - 1]} ${y}` : '';
};

/**
 * The period card for several months added together, in the shape the server uses for one period. Costs and profit are
 * null as soon as one month has no costs (the server does the same for "all time"), and for an empty list every
 * figure is 0.
 */
export function sumMonths(months) {
  const list = Array.isArray(months) ? months : [];
  const sum = (key) => list.reduce((total, m) => total + num(m?.[key]), 0);
  // Costs are null only when no rate exists at all (the server gives earlier months the first rate). Nothing to add up costs nothing.
  const known = list.length === 0 || list.every((m) => m && m.costs_mmk !== null && m.costs_mmk !== undefined);
  const costs = known ? sum('costs_mmk') : null;
  const moneyIn = sum('money_in_mmk');
  return {
    money_in_mmk: moneyIn,
    estimated_mmk: sum('estimated_mmk'),
    // Dollars are shown to the cent; summing cents avoids a 0.1 + 0.2 style tail.
    ai_cost_usd: Math.round(sum('ai_cost_usd') * 100) / 100,
    bills_mmk: sum('bills_mmk'),
    bills_usd: Math.round(sum('bills_usd') * 100) / 100,
    costs_mmk: costs,
    profit_mmk: costs === null ? null : moneyIn - costs,
  };
}

/** "Millions of kyat" figure for the chart tooltips: "3.1M Ks", or exact kyat while under 100,000 ("45,000 Ks"). */
export const millionsText = (n) => {
  const v = num(n);
  if (Math.abs(v) < 100000) return `${v.toLocaleString('en-US')} Ks`;
  return `${(v / 1e6).toFixed(1)}M Ks`;
};

/** The top of the chart's axis in millions: 1, 2, 4, 5, 8, 10, 20, ... never below 1, so an empty chart still has a scale. */
export const axisTop = (maxKs) => {
  const m = Math.max(0, num(maxKs)) / 1e6;
  if (m <= 1) return 1;
  const unit = 10 ** Math.floor(Math.log10(m));
  const n = m / unit;
  const step = n <= 1 ? 1 : n <= 2 ? 2 : n <= 4 ? 4 : n <= 5 ? 5 : n <= 8 ? 8 : 10;
  return step * unit;
};

/** An axis tick in millions: 8, 4, 0.5. */
export const tickText = (millions) => String(Number(millions.toFixed(1)));

/** Bar height as a percentage of the axis; never negative, never over 100, 0 for an empty axis. */
export const barPercent = (valueKs, topMillions) => {
  if (!(topMillions > 0)) return 0;
  const pct = (Math.max(0, num(valueKs)) / 1e6 / topMillions) * 100;
  return Math.min(100, pct);
};

/**
 * The sentence under the chart title, true for the months shown. Without a rate there are no costs, so no profit
 * is claimed.
 */
export function chartSubtitle(months, hasRate) {
  const list = Array.isArray(months) ? months : [];
  if (!hasRate) return 'Millions of kyat. Set a rate to see costs and profit.';
  if (list.length === 0) return 'Millions of kyat.';
  const known = list.filter((m) => m.profit_mmk !== null && m.profit_mmk !== undefined);
  if (known.length < list.length) return 'Millions of kyat.';   // some month has no profit figure: claim nothing about profit
  const losses = known.filter((m) => num(m.profit_mmk) < 0).length;
  if (losses === 1) return 'Millions of kyat. One month made a loss.';
  if (losses > 1) return `Millions of kyat. ${losses} months made a loss.`;
  if (known.every((m) => num(m.profit_mmk) > 0)) return 'Millions of kyat. Every month made a profit.';
  return 'Millions of kyat. No month made a loss.';
}

/** A month's title in the chart tooltips. */
export const barTitle = (m, hasRate, monthLabel) => {
  const base = `${monthLabel}: money in ${millionsText(m.money_in_mmk)}`;
  if (!hasRate || m.costs_mmk === null || m.costs_mmk === undefined) return base;
  const profit = num(m.profit_mmk);
  return `${base}, costs ${millionsText(m.costs_mmk)}, ${profit < 0 ? 'loss' : 'profit'} ${millionsText(Math.abs(profit))}`;
};

// ─── Per plan, rate history, bookkeeping ────────────────────────────────────────

export const PLAN_ROW_LABELS = { free: 'Free', trial: 'Free trial', plus: 'Plus', pro: 'Pro' };

const isNum = (v) => typeof v === 'number' && Number.isFinite(v);

/** AI dollars per person: "$0.258" under $1 (three decimals), else "$12.50"; "—" when there is no figure. */
export const perPersonUsd = (v) => {
  if (!isNum(v)) return '\u2014';
  return Math.abs(v) < 1 ? `$${v.toFixed(3)}` : fmtUsd(v);
};

/** The note under the per-plan table. The first sentence needs a rate and at least one free person. */
export function perPlanNote(data) {
  const rows = Array.isArray(data?.rows) ? data.rows : [];
  const free = rows.find((r) => r.plan === 'free');
  const name = monthName(data?.month);
  const when = data?.so_far === false && name ? `in ${name}` : 'this month';
  const parts = [];
  if (data?.rate && free && num(free.people) > 0 && num(free.ai_cost_mmk) > 0) {
    const each = Math.round(free.ai_cost_mmk / free.people);
    parts.push(`Free people cost about ${each.toLocaleString('en-US')} Ks each in AI ${when}.`);
  }
  parts.push('Bills are shared out by number of people. People are counted on the last day of the month (today for this month); gifts count on their plan. Rows are rounded separately.');
  return parts.join(' ');
}

/** "set 1 Dec by Lin Nyi Aung" (the email when the admin is gone). */
export const rateSetText = (rate) => {
  const who = rate?.set_by_name || rate?.set_by || '';
  const day = fmtDayMonth(rate?.set_at);
  return who ? `set ${day} by ${who}` : `set ${day}`;
};

/** "Changed 3 times"; '' unless the month changed more than once. */
export const changesText = (n) => (Number(n) > 1 ? `Changed ${Number(n)} times` : '');

/** This month in Yangon, as [year, month]. */
const yangonYm = (now) => {
  const parts = new Intl.DateTimeFormat('en-US', { timeZone: 'Asia/Yangon', year: 'numeric', month: '2-digit' }).formatToParts(now);
  const get = (type) => Number(parts.find((p) => p.type === type)?.value);
  return [get('year'), get('month')];
};

const ymString = (index) => `${Math.floor(index / 12)}-${String((index % 12) + 1).padStart(2, '0')}`;

/** The 24 months the bookkeeping file can be made for, this month first (marked "so far"). */
export function bookkeepingMonths(now = new Date()) {
  const [y, m] = yangonYm(now);
  const start = y * 12 + (m - 1);
  return Array.from({ length: 24 }, (_, i) => {
    const value = ymString(start - i);
    const label = `${monthName(value)} ${value.slice(0, 4)}${i === 0 ? ' (so far)' : ''}`;
    return { value, label };
  });
}

/** Last month (the accountant's usual month), as 'YYYY-MM'. */
export const defaultBookkeepingMonth = (now = new Date()) => bookkeepingMonths(now)[1].value;

/** The new-rate box as a problem text, or null when it is fine: kyat per $1, more than 0, under 1,000,000, at most 4 decimals. */
export const rateProblem = (text) => {
  const t = String(text ?? '').trim();
  const value = Number(t);
  return !/^\d+(\.\d{1,4})?$/.test(t) || value <= 0 || value >= 1e6
    ? 'Type kyat per $1: more than 0, under 1,000,000, at most 4 decimals.'
    : null;
};

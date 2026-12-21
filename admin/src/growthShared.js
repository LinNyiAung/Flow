// Pure helpers for the Growth pages (the Sign-up funnel now, Renewals next): step names, shares and their words,
// the funnel's rows, the biggest drop, the weekly-group shading and the month choices. All dates are Yangon dates.
import { dayKey } from './yangonTime';

export const STEP_LABELS = {
  signed_up: 'Signed up',
  verified: 'Verified their email',
  first_entry: 'Added a first entry',
  budget_or_goal: 'Set up a budget or goal',
  active_week1: 'Used the app on 3+ days in week 1',
  active_after_30: 'Still active after 30 days',
};

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
const MONTHS_LONG = [
  'January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December',
];

// The two steps that need time, and how many days a person needs before they are counted.
const TIMED_DAYS = { active_week1: 7, active_after_30: 30 };

/** A step's share of the people who had the chance (count / counted); null when nobody did. */
export const stepShare = (step) => {
  const counted = Number(step?.counted);
  if (!counted) return null;
  return Number(step.count) / counted;
};

/** "78%", "9.4%" (one decimal under 10%), "0%"; "—" for no share. */
export const pctText = (share) => {
  if (share === null || share === undefined || Number.isNaN(share)) return '—';
  const pct = share * 100;
  const tenths = Math.round(pct * 10) / 10;   // decide the bucket after rounding: 9.96 is "10%", 0.04 is "0%"
  if (tenths > 0 && tenths < 10) return `${tenths.toFixed(1)}%`;
  return `${Math.round(pct)}%`;
};

/** "Up from 74%", "Down from 80%" or "Same as October" against the month before; '' when either share is missing. */
export const changeText = (cur, prev, prevName) => {
  if (cur === null || cur === undefined || prev === null || prev === undefined) return '';
  const a = pctText(cur);
  const b = pctText(prev);
  if (a === b) return `Same as ${prevName}`;
  return cur > prev ? `Up from ${b}` : `Down from ${b}`;
};

const plural = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`;

/** "Half of them added it within 12 minutes of signing up" (hours or days for a longer wait); '' for no median. */
export const medianText = (minutes) => {
  if (minutes === null || minutes === undefined || Number.isNaN(Number(minutes))) return '';
  const m = Math.max(0, Math.round(Number(minutes)));
  let span;
  if (m < 60) span = plural(m, 'minute');
  else if (m < 1440) span = plural(Math.round(m / 60), 'hour');
  else span = plural(Math.round(m / 1440), 'day');
  return `Half of them added it within ${span} of signing up`;
};

/** "Not final: 120 joined less than 30 days ago" for a timed step with people still waiting; '' otherwise. */
export const notFinalText = (step, signedUp) => {
  const days = TIMED_DAYS[step?.id];
  if (!days) return '';
  const waiting = Number(signedUp) - Number(step.counted);
  if (!(waiting > 0)) return '';
  return `Not final: ${waiting.toLocaleString('en-US')} joined less than ${days} days ago`;
};

/** One row per step for FunnelBars: { id, label, count, share, sub }. */
export const funnelRows = (data) => {
  const steps = Array.isArray(data?.steps) ? data.steps : [];
  const signedUp = Number(steps.find((s) => s.id === 'signed_up')?.count) || 0;
  return steps.map((step) => {
    let sub = '';
    if (step.id === 'verified') {
      const missing = Number(step.counted) - Number(step.count);
      if (missing > 0) sub = `${missing.toLocaleString('en-US')} haven't verified their email yet`;
    } else if (step.id === 'first_entry') {
      sub = medianText(data?.first_entry_median_minutes);
    } else {
      sub = notFinalText(step, signedUp);
    }
    return { id: step.id, label: STEP_LABELS[step.id] || step.id, count: Number(step.count) || 0, share: stepShare(step), sub };
  });
};

/**
 * The step whose share falls the most from the step before it: { id, label, share (the fall, 0-1), text }. `text` is
 * "never verify" for the email step and "stop here" for the others. Null with no sign-ups or no fall at all.
 */
export const biggestDrop = (steps) => {
  const list = Array.isArray(steps) ? steps : [];
  if (!(Number(list[0]?.count) > 0)) return null;
  let best = null;
  for (let i = 1; i < list.length; i += 1) {
    const before = stepShare(list[i - 1]);
    const now = stepShare(list[i]);
    if (before === null || now === null) continue;
    const fall = before - now;
    if (fall > 0 && (!best || fall > best.share)) {
      best = {
        id: list[i].id,
        label: STEP_LABELS[list[i].id] || list[i].id,
        share: fall,
        text: list[i].id === 'verified' ? 'never verify' : 'stop here',
      };
    }
  }
  return best;
};

/** The jade shade for a weekly-group cell: darker is a bigger share; '' for no share. */
export const shareShade = (share) => {
  if (share === null || share === undefined || Number.isNaN(share)) return '';
  if (share < 0.2) return 'bg-jade/10';
  if (share < 0.4) return 'bg-jade/20';
  if (share < 0.6) return 'bg-jade/35';
  if (share < 0.8) return 'bg-jade/50';
  return 'bg-jade/70';
};

/** "2026-11-16" -> "16 Nov". */
export const weekLabel = (iso) => {
  const [, m, d] = String(iso || '').split('-').map(Number);
  if (!m || !d) return '—';
  return `${d} ${MONTHS[m - 1]}`;
};

/** "2026-11" -> "November". */
export const monthName = (value) => {
  const m = Number(String(value || '').split('-')[1]);
  return MONTHS_LONG[m - 1] || '';
};

const monthParts = (now) => {
  const [y, m] = dayKey(now).split('-').map(Number);
  return { y, m };
};
const monthValue = (y, m) => `${y}-${String(m).padStart(2, '0')}`;

/** This month (Yangon) and the 3 before, newest first: [{ value: '2026-12', label: 'Dec' }, ...]. */
export const funnelMonths = (now = new Date()) => {
  const { y, m } = monthParts(now);
  return [0, 1, 2, 3].map((back) => {
    const index = y * 12 + (m - 1) - back;
    const year = Math.floor(index / 12);
    const month = (index % 12) + 1;
    return { value: monthValue(year, month), label: MONTHS[month - 1] };
  });
};

/** The last full Yangon month, "2026-11" in December 2026. */
export const defaultFunnelMonth = (now = new Date()) => funnelMonths(now)[1].value;

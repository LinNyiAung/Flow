import { fmtRelativeDay, fmtWhen } from './yangonTime';
import { PLANS, planLabel } from './planLabels';

/** 'live' | 'scheduled' | 'ended' for an announcement at `now`. */
export const statusOf = (a, now = new Date()) => {
  if (new Date(a.starts_at) > now) return 'scheduled';
  if (a.ends_at && new Date(a.ends_at) <= now) return 'ended';
  return 'live';
};

/** "All plans" when every plan is listed, otherwise the plan names ("Plus, Pro"). */
export const plansText = (plans) => {
  const list = plans ?? [];
  if (PLANS.every((p) => list.includes(p))) return 'All plans';
  return list.length ? list.map(planLabel).join(', ') : 'No plans';
};

/** "1 live, 1 scheduled" (ended ones are left out); "None live or scheduled" when there are none. */
export const announcementCounts = (items, now = new Date()) => {
  const n = (s) => items.filter((a) => statusOf(a, now) === s).length;
  const parts = [];
  if (n('live')) parts.push(`${n('live')} live`);
  if (n('scheduled')) parts.push(`${n('scheduled')} scheduled`);
  return parts.length ? parts.join(', ') : 'None live or scheduled';
};

/** The short state line of the read-only list: "Live until 17 Apr", "Live", "From 21 Dec, 1:30 AM". */
export const announcementWhen = (a, status, now = new Date()) => {
  if (status === 'scheduled') return `From ${fmtWhen(a.starts_at, now)}`;
  if (status === 'ended') return `Ended ${fmtRelativeDay(a.ends_at, now)}`;
  return a.ends_at ? `Live until ${fmtRelativeDay(a.ends_at, now)}` : 'Live';
};

const STYLE_WORD = { info: 'Info', warning: 'Warning' };

/**
 * The grey line under an announcement's state label, in Yangon time:
 * "Info · All plans · from 2 Apr · until 17 Apr" (live), "Warning · All plans · from Today, 1:30 AM" (scheduled),
 * "Info · All plans · ended 17 Apr" (ended). A live one with no end says "no end".
 */
export const announcementMeta = (a, status, now = new Date()) => {
  const parts = [STYLE_WORD[a.style] ?? String(a.style), plansText(a.plans)];
  if (status === 'scheduled') parts.push(`from ${fmtWhen(a.starts_at, now)}`);
  else if (status === 'ended') parts.push(`ended ${fmtRelativeDay(a.ends_at, now)}`);
  else parts.push(`from ${fmtRelativeDay(a.starts_at, now)}`, a.ends_at ? `until ${fmtRelativeDay(a.ends_at, now)}` : 'no end');
  return parts.join(' \u00b7 ');
};

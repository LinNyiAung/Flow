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

const STYLE_WORD = { info: 'Info', warning: 'Warning' };

/**
 * The grey line under an announcement's state label, in Yangon time:
 * "Info · All plans · until 17 Apr" (live), "Warning · All plans · from Today, 1:30 AM" (scheduled),
 * "Info · All plans · ended 17 Apr" (ended). A live one with no end says "no end".
 */
export const announcementMeta = (a, status, now = new Date()) => {
  const parts = [STYLE_WORD[a.style] ?? String(a.style), plansText(a.plans)];
  if (status === 'scheduled') parts.push(`from ${fmtWhen(a.starts_at, now)}`);
  else if (status === 'ended') parts.push(`ended ${fmtRelativeDay(a.ends_at, now)}`);
  else parts.push(a.ends_at ? `until ${fmtRelativeDay(a.ends_at, now)}` : 'no end');
  return parts.join(' \u00b7 ');
};

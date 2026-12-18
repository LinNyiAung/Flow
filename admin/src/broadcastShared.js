import { fmtTime } from './yangonTime';

// Each audience: its count key, the key counting those with a push-capable device, and how it reads in a sentence.
// `who` completes "Schedule this for ...?".
export const BROADCAST_TARGETS = [
  { value: 'all', label: 'Everyone', statKey: 'total_users', pushKey: 'users_with_push_enabled', sentence: 'all users', who: 'everyone' },
  { value: 'free', label: 'Free', statKey: 'free_users', pushKey: 'free_with_push', sentence: 'all free users', who: 'everyone on Free' },
  { value: 'plus', label: 'Plus', statKey: 'plus_users', pushKey: 'plus_with_push', sentence: 'all Plus users', who: 'everyone on Plus' },
  { value: 'pro', label: 'Pro', statKey: 'pro_users', pushKey: 'pro_with_push', sentence: 'all Pro users', who: 'everyone on Pro' },
  { value: 'paid', label: 'Paid', statKey: 'paid_users', pushKey: 'paid_with_push', sentence: 'all paid users (Plus and Pro)', who: 'everyone on Plus or Pro' },
];

export const BROADCAST_TYPES = [
  { value: 'system_broadcast', label: 'System message' },
  { value: 'admin_announcement', label: 'Announcement' },
];

export const fmtNum = (v) => (Number(v) || 0).toLocaleString();

export const targetLabel = (value) => BROADCAST_TARGETS.find((t) => t.value === value)?.label ?? value;
export const typeLabel = (value) => BROADCAST_TYPES.find((t) => t.value === value)?.label ?? value;

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
const dayParts = new Intl.DateTimeFormat('en-GB', { timeZone: 'Asia/Yangon', weekday: 'short', day: 'numeric', month: 'numeric' });

/** "Fri 18 Dec" on the Yangon calendar ('' when the value is missing or invalid). */
export const fmtYangonWeekdayDay = (value) => {
  if (!value) return '';
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return '';
  const p = Object.fromEntries(dayParts.formatToParts(d).map((x) => [x.type, x.value]));
  return `${p.weekday} ${p.day} ${MONTHS[Number(p.month) - 1]}`;
};

/** "Fri 18 Dec, 6:00 PM" on the Yangon clock ('' when the value is missing or invalid). */
export const fmtYangonSchedule = (value) => {
  const day = fmtYangonWeekdayDay(value);
  return day ? `${day}, ${fmtTime(value)}` : '';
};

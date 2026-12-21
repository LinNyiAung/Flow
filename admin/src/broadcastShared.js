import { dayKey, fmtTime, fmtYangonSchedule } from './yangonTime';
import { fmtCount } from './numbers';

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

/** How long a send now is held, and an Undo is possible (the server's hold is the same 10 seconds). */
export const HOLD_MS = 10 * 1000;

export const UNDO_HINT = "You can undo for 10 seconds after it's scheduled or sent.";

/** The audience of a history row ("Everyone", "Saved group: Plus ending in 7 days"). A plain target value works too. */
export const targetLabel = (rowOrTarget) => {
  const row = typeof rowOrTarget === 'string' ? { target: rowOrTarget } : (rowOrTarget || {});
  if (row.target === 'group') return row.group_name ? `Saved group: ${row.group_name}` : 'Saved group';
  return BROADCAST_TARGETS.find((t) => t.value === row.target)?.label ?? row.target;
};
export const typeLabel = (value) => BROADCAST_TYPES.find((t) => t.value === value)?.label ?? value;

const people = (n) => (Number(n) === 1 ? '1 person' : `${fmtCount(n)} people`);

/** "Reaches about 1,240 people (980 with a phone)" from a group's count answer ('' before it is known). */
export const groupReachText = (count) => {
  if (!count) return '';
  return `Reaches about ${people(count.count)} (${fmtCount(count.with_push)} with a phone)`;
};

/** The toast after a test send: where it went, by the number of phones the server pushed to. */
export const testSentText = (devices) => {
  const n = Number(devices) || 0;
  if (n <= 0) return 'Sent to your app inbox. No phone is signed in with your account, so no push went out.';
  return `Sent to your app inbox and ${n} ${n === 1 ? 'phone' : 'phones'}.`;
};

/** The toast for a send held for its 10 seconds: "Sending to 12,480 people in 10 s". */
export const holdText = (n, secondsLeft) => `Sending to ${people(n)} in ${secondsLeft} s`;

/**
 * The toast after a schedule (Yangon time): "Broadcast scheduled for everyone at 6:00 PM" for today, with the day when
 * it is another one: "Broadcast scheduled for everyone at Thu 16 Apr, 6:00 PM". `now` is for tests.
 */
export const scheduledToastText = (who, iso, now = new Date()) => {
  const today = dayKey(iso) === dayKey(now);
  return `Broadcast scheduled for ${who} at ${today ? fmtTime(iso) : fmtYangonSchedule(iso)}`;
};

/**
 * When the Undo button must stop (ms). The server's own deadline when the answer carries a usable one, else 10 seconds
 * from the moment the answer arrived. Never later than 10 seconds after arrival either, so a browser clock that is
 * behind the server's cannot offer Undo after the send. Undo is never offered past the real send. One second is taken
 * off, so a lagging browser clock never shows Undo after the send.
 */
export const undoDeadline = (undoUntil, arrivedAt) => {
  const fallback = arrivedAt + HOLD_MS - 1000;
  const server = undoUntil ? new Date(undoUntil).getTime() : NaN;
  if (Number.isNaN(server)) return fallback;
  return Math.min(server - 1000, fallback);
};

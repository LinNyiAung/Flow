// Pure helpers for the Activity log: action names, the day groups and the avatar letter.
import { fmtRelativeDay } from './yangonTime';

// What the log calls each action the server writes. Anything not listed falls back to its code in plain words.
const ACTION_NAMES = {
  admin_locked_out: 'Admin locked out',
  admin_login: 'Admin signed in',
  admin_login_failed: 'Failed admin sign-in',
  admin_password_reset: 'Admin password reset',
  admin_reset_code_sent: 'Admin reset code sent',
  admin_role_changed: 'Admin role changed',
  ai_setting_reset: 'AI setting reset',
  ai_setting_update: 'AI setting changed',
  announcement_create: 'Announcement added',
  announcement_delete: 'Announcement deleted',
  announcement_update: 'Announcement changed',
  app_control_update: 'App control',
  bill_added: 'Bill added',
  bill_changed: 'Bill price changed',
  bill_ended: 'Bill stopped',
  bill_removed: 'Bill removed',
  broadcast_cancelled: 'Broadcast cancelled',
  broadcast_notification: 'Broadcast sent',
  broadcast_scheduled: 'Broadcast scheduled',
  categories_reordered: 'Categories reordered',
  category_created: 'Category added',
  category_hidden: 'Category hidden',
  category_updated: 'Category changed',
  changed_password: 'Password changed',
  created_admin: 'Admin added',
  created_app_version: 'App version published',
  deleted_admin: 'Admin deleted',
  deleted_app_version: 'App version deleted',
  deleted_user: 'User deleted',
  estimates_repriced: 'Estimates re-priced',
  exchange_rate_set: 'Dollar rate set',
  feedback_deleted: 'Feedback deleted',
  feedback_status_changed: 'Feedback status changed',
  payment_edited: 'Payment edited',
  payment_removed: 'Payment removed',
  plans_update: 'Plans changed',
  reset_user_usage: 'Usage reset',
  tunables_update: 'Numbers and times changed',
  updated_app_version: 'App version changed',
  updated_profile: 'Profile updated',
  updated_user_subscription: 'Plan changed',
  upgrade_request_done: 'Upgrade request marked done',
  upgrade_request_granted: 'Upgrade granted',
  user_email_changed: 'Email changed',
  user_message_sent: 'Message sent',
  user_profile_updated: 'User profile changed',
  user_reset_code_sent: 'Reset code sent',
  user_signed_out: 'User signed out',
  user_suspended: 'User suspended',
  user_unsuspended: 'User unsuspended',
};

/** "plan_given" -> "Plan given" (the code in plain words, first letter big). */
const plainWords = (code) => {
  const text = String(code || '').replace(/_/g, ' ').trim();
  return text ? text.charAt(0).toUpperCase() + text.slice(1) : '';
};

/** The name shown for an action code. */
export const actionName = (code) => ACTION_NAMES[code] || plainWords(code);

// Actions that remove something, refuse someone or lock them out get a red pill; the rest are green.
const RED_ACTIONS = new Set([
  'admin_locked_out', 'admin_login_failed', 'deleted_admin', 'deleted_app_version', 'deleted_user', 'feedback_deleted',
  'announcement_delete', 'bill_removed', 'payment_removed', 'user_suspended',
]);

/** The pill colour (a Badge tone) for an action code. */
export const actionTone = (code) => (RED_ACTIONS.has(code) ? 'red' : 'jade');

/** The letter in an admin's avatar: the first letter of their email, upper case ("?" for nothing). */
export const adminInitial = (email) => {
  const first = Array.from(String(email || '').trim())[0];
  return first ? first.toUpperCase() : '?';
};

const ZONE = 'Asia/Yangon';
const parts = (d, options) => Object.fromEntries(new Intl.DateTimeFormat('en-GB', { timeZone: ZONE, ...options }).formatToParts(d).map((p) => [p.type, p.value]));

const toDate = (value) => {
  if (value === null || value === undefined || value === '') return null;
  const d = value instanceof Date ? value : new Date(value);
  return Number.isNaN(d.getTime()) ? null : d;
};

/** The Yangon calendar day as "2026-12-18" ('' for no date). */
export const dayKey = (value) => {
  const d = toDate(value);
  if (!d) return '';
  const p = parts(d, { year: 'numeric', month: '2-digit', day: '2-digit' });
  return `${p.year}-${p.month}-${p.day}`;
};

/** "Today, 18 December", "Yesterday, 17 December", "Friday, 12 December", "Friday, 12 December 2025" (Yangon time). */
export const dayHeading = (value, now = new Date()) => {
  const d = toDate(value);
  if (!d) return 'No date';
  const p = parts(d, { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' });
  const dayMonth = `${p.day} ${p.month}`;
  const rel = fmtRelativeDay(d, now);
  if (rel === 'Today' || rel === 'Yesterday') return `${rel}, ${dayMonth}`;
  const sameYear = p.year === parts(now, { year: 'numeric' }).year;
  return `${p.weekday}, ${dayMonth}${sameYear ? '' : ` ${p.year}`}`;
};

/** "11:42:05 AM" in Yangon time ('' for no date): the exact time, for a tooltip. */
export const fmtClockSeconds = (value) => {
  const d = toDate(value);
  if (!d) return '';
  const p = parts(d, { hour: 'numeric', minute: '2-digit', second: '2-digit', hourCycle: 'h23' });
  const h = Number(p.hour) % 24;
  return `${h % 12 || 12}:${p.minute}:${p.second} ${h < 12 ? 'AM' : 'PM'}`;
};

/** Rows (newest first) in runs of the same Yangon day: [{ key, heading, rows }]. Order is kept. */
export const groupByDay = (rows, now = new Date()) => {
  const groups = [];
  for (const row of rows || []) {
    const key = dayKey(row.timestamp) || 'none';
    const last = groups[groups.length - 1];
    if (last && last.key === key) last.rows.push(row);
    else groups.push({ key, heading: dayHeading(row.timestamp, now), rows: [row] });
  }
  return groups;
};

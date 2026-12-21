// Pure helpers for the Activity log: action names and the day groups.
import { dayHeading, dayKey } from './yangonTime';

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
  app_control_change_undone: 'App control change undone',
  announcement_change_undone: 'Announcement change undone',
  broadcast_test_sent: 'Test broadcast sent',
  feedback_assigned: 'Feedback assigned',
  feedback_reply_sent: 'Feedback reply sent',
  group_created: 'Saved group added',
  group_deleted: 'Saved group deleted',
  group_updated: 'Saved group changed',
  plan_schedule_cancelled: 'Scheduled plan change cancelled',
  plan_schedule_created: 'Plan change scheduled',
  plan_schedule_ended: 'Scheduled plan change ended',
  plan_schedule_failed: 'Scheduled plan change failed',
  plan_schedule_missed: 'Scheduled plan change missed',
  plan_schedule_started: 'Scheduled plan change started',
  plans_change_undone: 'Plans change undone',
  upgrade_request_assigned: 'Upgrade request assigned',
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
  currencies_reordered: 'Currencies reordered',
  currency_created: 'Currency added',
  currency_switched_off: 'Currency switched off',
  currency_switched_on: 'Currency switched on',
  currency_updated: 'Currency changed',
  created_app_version: 'App version published',
  deleted_admin: 'Admin deleted',
  deleted_app_version: 'App version deleted',
  deleted_user: 'User deleted',
  estimates_repriced: 'Estimates re-priced',
  exchange_rate_set: 'Dollar rate set',
  alert_email_choice_changed: 'Alert emails changed',
  alert_settings_changed: 'Alert settings changed',
  alert_test_sent: 'Test alert sent',
  job_run_now: 'Job run now',
  mail_test_sent: 'Test email sent',
  feedback_deleted: 'Feedback deleted',
  funnel_exported: 'Sign-up funnel downloaded',
  renewals_exported: 'Renewals list downloaded',
  bookkeeping_exported: 'Bookkeeping file downloaded',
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
  tag_created: 'Tag added',
  tag_deleted: 'Tag deleted',
  tag_updated: 'Tag changed',
  user_email_changed: 'Email changed',
  user_held: 'User deleted (held 30 days)',
  user_insight_regenerated: 'Weekly insight rewritten',
  user_message_sent: 'Message sent',
  user_note_added: 'Note added',
  user_note_deleted: 'Note deleted',
  user_note_edited: 'Note changed',
  user_plan_refresh_sent: 'Plan refresh sent',
  user_profile_updated: 'User profile changed',
  user_removed_for_good: 'User removed for good',
  user_reset_code_sent: 'Reset code sent',
  user_restored: 'User restored',
  user_reset_codes_unlocked: 'Sign-in codes unlocked',
  user_signed_out: 'User signed out',
  user_stuck_report_released: 'Stuck report released',
  user_suspended: 'User suspended',
  user_tag_added: 'Tag put on a person',
  user_tag_removed: 'Tag taken off a person',
  user_tags_changed: "Person's tags changed",
  user_trial_extended: 'Trial extended',
  user_unsuspended: 'User unsuspended',
  users_exported: 'People list downloaded',
};

/** "plan_given" -> "Plan given" (the code in plain words, first letter big). */
const plainWords = (code) => {
  const text = String(code || '').replace(/_/g, ' ').trim();
  return text ? text.charAt(0).toUpperCase() + text.slice(1) : '';
};

/** A row written by the panel's own hourly job (the purge of held accounts): no admin id, the address "system". */
export const isSystemActor = (log) => !!log && !log.admin_id && String(log.admin_email || '').trim().toLowerCase() === 'system';

/** Who did it: "System" for the job's rows, else the admin's (or failed sign-in) address. */
export const actorText = (log) => (isSystemActor(log) ? 'System' : String(log?.admin_email ?? ''));

/** The name shown for an action code. */
export const actionName = (code) => ACTION_NAMES[code] || plainWords(code);

// Actions that remove something, refuse someone or lock them out get a red pill; the rest are green.
const RED_ACTIONS = new Set([
  'admin_locked_out', 'admin_login_failed', 'deleted_admin', 'deleted_app_version', 'deleted_user', 'user_held', 'feedback_deleted',
  'announcement_delete', 'bill_removed', 'payment_removed', 'user_suspended',
  'tag_deleted', 'user_note_deleted', 'user_removed_for_good',
  'group_deleted', 'plan_schedule_cancelled', 'plan_schedule_missed', 'plan_schedule_failed',
]);

/** The tabs above the log. The empty value is "Everything": the server is sent no `kind` at all for it. */
export const LOG_KINDS = [
  { value: '', label: 'Everything' },
  { value: 'changes', label: 'Changes' },
  { value: 'sign_ins', label: 'Sign-ins' },
  { value: 'downloads', label: 'Downloads' },
];

const KIND_NOUN = { changes: 'changes', sign_ins: 'sign-ins', downloads: 'downloads' };

/**
 * The query the Activity log sends for one page: only what is set (an empty `kind` would be refused by the server,
 * so "Everything" leaves it out; empty filters are left out too).
 */
export const logQuery = ({ page = 0, pageSize = 50, action = '', adminEmail = '', userEmail = '', kind = '' } = {}) => {
  const params = { skip: Math.max(0, page) * pageSize, limit: pageSize };
  if (action) params.action = action;
  if (adminEmail) params.admin_email = adminEmail;
  if (userEmail) params.user_email = userEmail;
  if (kind && KIND_NOUN[kind]) params.kind = kind;
  return params;
};

/** What the log says when a page has no rows, naming the tab: "No sign-ins match these filters". */
export const emptyLogText = (kind, filtered) => {
  const noun = KIND_NOUN[kind];
  if (filtered) return noun ? `No ${noun} match these filters` : 'No activity matches these filters';
  return noun ? `No ${noun} yet` : 'No activity logs found';
};

/** One log row for the Overview card: who did it, what they did, and the person it was done to ('' if none). */
export const activitySentence = (log) => ({
  who: actorText(log),
  action: actionName(log?.action),
  on: String(log?.target_user_email ?? ''),
});

/** The pill colour (a Badge tone) for an action code. */
export const actionTone = (code) => (RED_ACTIONS.has(code) ? 'red' : 'jade');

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

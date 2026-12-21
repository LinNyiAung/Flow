// Plain-English refusals for the actions on a person (and the bulk actions). The server's own text for each 409 `code`
// (single actions) or failed-row `reason` (bulk actions). The panel shows these so the words stay the same wherever a
// refusal appears. Kept apart from people.js: only the pop-ups and cards that act on a person need it.

export const REFUSAL_TEXT = {
  // Family books
  family_not_found: 'That family book no longer exists.',
  // Fix it
  plan_locked: 'Their plan has no weekly insights.',
  cost_cap: 'They have reached their monthly AI cost cap.',
  too_soon: 'Their insight was already rewritten in the last 24 hours.',
  no_book: 'They have no book to write an insight for.',
  user_suspended: 'They are suspended. Unsuspend them first.',
  reports_paused: 'Reports are paused in App control.',
  still_running: 'The report is still being written. Try again in a few minutes.',
  nothing_stuck: 'No report of theirs has been waiting for 5 minutes.',
  // Sign-in and trial
  not_locked: 'Their reset codes are not locked.',
  no_trial: 'They are not on a running trial.',
  // Bulk plan changes
  would_downgrade: 'They already have a higher plan or a longer one, so the gift would not help.',
  changed: 'Their plan changed while this was running. Try again.',
  not_paid: 'Only people on a paid plan can be extended.',
  lifetime: 'Their plan has no end date.',
  not_found: 'Person not found.',
  tag_not_found: 'That tag no longer exists.',
  tag_exists: 'A tag with that name already exists.',
  not_author: 'Only the person who wrote it can do that.',
  // Deleting, Recently deleted, Restore and Remove for good now
  already_deleted: 'They were already deleted.',
  not_deleted: 'They are not in Recently deleted any more.',
  confirm_mismatch: 'That is not their email.',
  // Currencies
  currency_exists: 'A currency with that code already exists.',
  alias_taken: 'Another currency already uses that word.',
  last_active: 'At least one currency must stay on.',
  signup_currency: 'New accounts start in this currency, so it stays on.',
  currency_not_found: 'That currency no longer exists.',
  bad_aliases: 'Words: at most 20, each at most 20 characters.',
  no_changes: 'Nothing was changed.',
  bad_value: 'That field can\'t be empty.',
  bad_order: 'The list changed while you were ordering it. Reload and try again.',
  // Growth and Money
  month_in_future: "That month hasn't started yet.",
  // Background jobs and mail (the tests and alerts have their own codes: `too_soon` above is another refusal)
  job_not_found: 'That job no longer exists.',
  job_not_runnable: 'This job only runs on its own schedule.',
  job_running: 'It is running right now. Try again when it finishes.',
  scheduler_off: 'The scheduler is not running on the server.',
  test_email_too_soon: 'Wait a minute before sending another test email.',
  mail_failed: "The email couldn't be sent.",
  alert_test_too_soon: 'Wait a minute before sending another test alert.',
  // Round E: assigning, renewing, saved groups, test sends, undo and scheduled plan changes
  not_assignable: 'That person is not an admin who can take this.',
  request_already_handled: 'That request was already handled.',
  not_offered: 'Renew as before no longer applies to them.',
  invalid_rules: 'Those rules are not valid. Check each one.',
  group_not_found: 'That saved group no longer exists.',
  group_exists: 'A group with that name already exists.',
  too_many_groups: 'You can keep at most 50 groups.',
  no_app_account: 'No app account uses your email. Sign up in the app with it to get test messages.',
  too_many_tests: 'You can send 20 tests an hour. Try again later.',
  changed_since: 'Someone changed this since you opened it. Reload, then make your change again.',
  use_end_now: 'This change is running as a schedule. Use End now on it.',
  nothing_to_undo: 'This change has nothing left to undo.',
  already_undone: 'This change was already undone.',
  schedule_overlap: 'Another schedule changes the same thing at that time.',
  not_schedulable: 'Only limits, cost caps, prices and family sizes can be scheduled.',
  price_needs_super_admin: 'Only a super admin can change or undo a price.',
  not_scheduled: 'That schedule already started or was cancelled.',
  not_running: 'That schedule is not running.',
};

// These carry more than our sentence can (which rule is wrong, who changed it and when): the server's own message wins.
const SERVER_TEXT_WINS = new Set(['invalid_rules', 'changed_since', 'price_needs_super_admin']);

/** The text for a refusal code, with `fallback` (usually the server's own message) for one we don't know. */
export const refusalText = (code, fallback = 'Something went wrong') => REFUSAL_TEXT[code] || fallback;

/**
 * What to show for a failed action: a known 409 `detail.code` becomes plain English (`too_soon` adds when it can be
 * done again); anything else keeps the error's own message. `when` formats a time (`fmtWhen` in the panel).
 */
export const actionErrorMessage = (err, fallback = 'Something went wrong', when = (v) => String(v)) => {
  const detail = err && typeof err === 'object' ? err.detail : null;
  const code = detail && typeof detail === 'object' ? detail.code : null;
  if (code && REFUSAL_TEXT[code]) {
    if (SERVER_TEXT_WINS.has(code) && typeof detail.message === 'string' && detail.message) return detail.message;
    const text = REFUSAL_TEXT[code];
    return code === 'too_soon' && detail.retry_at ? `${text} Try again after ${when(detail.retry_at)}.` : text;
  }
  return (err && err.message) || fallback;
};

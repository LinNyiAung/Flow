const CATEGORY_LABELS = {
  bug: 'Bug',
  feature_request: 'Feature request',
  usability: 'Usability',
  general: 'General',
};

/** "Bug", "Feature request", "Usability", "General"; any other value reads as plain words with a capital first letter. */
export const categoryLabel = (category) => {
  const key = String(category ?? '');
  if (CATEGORY_LABELS[key]) return CATEGORY_LABELS[key];
  const words = key.replace(/_/g, ' ').trim();
  return words ? words.charAt(0).toUpperCase() + words.slice(1) : '';
};

/** The average rating as the design writes it ("4.3"), or "–" when there is none (nothing rated counts as none). */
export const fmtAverage = (value) => (typeof value === 'number' && Number.isFinite(value) && value > 0 ? value.toFixed(1) : '\u2013');

export const STATUS_OPTIONS = [
  { value: 'pending', label: 'Pending' },
  { value: 'waiting', label: 'Waiting on user' },
  { value: 'reviewed', label: 'Reviewed' },
  { value: 'resolved', label: 'Resolved' },
];

export const STATUS_FILTERS = [
  { value: '', label: 'All statuses' },
  { value: 'pending', label: 'Waiting for review' },
  { value: 'waiting', label: 'Waiting on user' },
  { value: 'reviewed', label: 'Reviewed' },
  { value: 'resolved', label: 'Resolved' },
];

const TONES = { pending: 'gold', waiting: 'blue', reviewed: 'grey', resolved: 'jade' };

/** The Badge tone of a status; anything unknown reads as pending (gold). */
export const statusTone = (status) => TONES[status] ?? 'gold';

/** "Waiting on user", "Reviewed" ...; an unknown value is shown as it is. */
export const statusLabel = (status) => STATUS_OPTIONS.find((o) => o.value === status)?.label ?? String(status ?? '');

export const REPLY_MAX = 300;

/** The reply box's counter: "91 of 300 characters". */
export const replyCounter = (text) => `${String(text ?? '').length} of ${REPLY_MAX} characters`;

/** What is wrong with a reply, in plain words, or null when it can be sent (the server trims the text). */
export const replyProblem = (text) => {
  const value = String(text ?? '');
  if (value.trim() === '') return 'Write a reply';
  if (value.trim().length > REPLY_MAX) return `At most ${REPLY_MAX} characters`;
  return null;
};

/** The "After sending" choices of the reply pop-up. */
export const AFTER_OPTIONS = ['reviewed', 'waiting', 'resolved'].map((v) => STATUS_OPTIONS.find((o) => o.value === v));

/** The line under the reply box. */
export const replyIntro = (then) => `Goes to their app inbox and phone. The feedback is marked ${statusLabel(then)}.`;

/** "2 selected". */
export const bulkSummary = (n) => `${n} selected`;

/**
 * The toast after a bulk action: "Updated 3. 1 could not be changed: Person not found." `failed` is the server's
 * [{ id, reason, message }]; each different message is said once.
 */
export const bulkResultText = (done = [], failed = []) => {
  const head = done.length === 0 ? 'Nothing was changed.' : `Updated ${done.length}.`;
  if (failed.length === 0) return head;
  const reasons = [...new Set(failed.map((f) => f.message || 'Something went wrong'))];
  return `${head} ${failed.length} could not be changed: ${reasons.join('; ')}.`;
};

// Words and rules for the Recently deleted page and the delete pop-up (pure, so they are tested).

import { fmtDayMonth } from './yangonTime';

export const HOLD_DAYS = 30;
export const REASON_MAX = 200; // the server refuses a longer reason (422)

/**
 * A day as "18 Jan" on the Yangon calendar ('' when missing or invalid). One rule for every date of the hold: the
 * server writes the hold and removal days in the Activity log on the Yangon calendar too ("... on 2027-01-18 (Yangon)").
 */
export const yangonDay = (iso) => {
  if (iso === null || iso === undefined || iso === '') return '';
  const day = fmtDayMonth(iso);
  return day === '—' ? '' : day;
};

/** "Today" (nought days left), "1 day" or "N days". The server rounds up, so 0 means less than a day, not 30 days. */
export const daysLeftText = (n) => {
  const days = Number(n);
  if (!(days > 0)) return 'Today';
  return days === 1 ? '1 day' : `${days} days`;
};

/** 'gold' at 7 days or fewer (soon gone), else 'ink'. */
export const daysTone = (n) => (Number(n) <= 7 ? 'gold' : 'ink');

/** Who deleted: their name, else their email, else "a removed admin" (the admin has since been deleted). */
export const deletedByText = (item) => {
  const by = item && item.deleted_by;
  if (!by) return 'a removed admin';
  return by.name || by.email || 'a removed admin';
};

/** "Removed for good on 18 Jan" (Yangon day of `removed_on`); '' when the date is missing. */
export const removalLine = (iso) => {
  const day = yangonDay(iso);
  return day ? `Removed for good on ${day}` : '';
};

/** The toast after an admin's delete: says the hold is real and when it ends. */
export const deletedToast = (email, removedOn) => {
  const day = yangonDay(removedOn);
  return `${email} deleted. You can restore them for ${HOLD_DAYS} days${day ? `, until ${day}` : ''}.`;
};

/**
 * True when a refused Restore or Remove means the person is no longer held (404 not found, 409 not_deleted or
 * already_deleted): the list is stale and should be reloaded. A wrong typed email (409 confirm_mismatch) is not that.
 */
export const stateMovedOn = (err) => !!err && (err.status === 404 || err.status === 409)
  && !(err.detail && typeof err.detail === 'object' && err.detail.code === 'confirm_mismatch');

/** True when the typed text is the person's email (case and spaces ignored, as the server does). */
export const sameEmail = (typed, email) => String(typed || '').replace(/\s+/g, '').toLowerCase() === String(email || '').replace(/\s+/g, '').toLowerCase()
  && String(email || '').trim() !== '';

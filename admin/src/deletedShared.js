// Words and rules for the Recently deleted page and the delete pop-up (pure, so they are tested).

export const HOLD_DAYS = 30;
export const REASON_MAX = 200; // the server refuses a longer reason (422)

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

/**
 * A day as "18 Jan", on the UTC calendar ('' when missing or invalid). One rule for every date of the hold: the server
 * writes the removal date in the Activity log on the UTC calendar ("removed for good on 2027-01-18"), so the page uses
 * the same calendar and the two never differ by a day (the Yangon clock is 6.5 hours ahead of it).
 */
export const utcDay = (iso) => {
  if (iso === null || iso === undefined || iso === '') return '';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '';
  return `${d.getUTCDate()} ${MONTHS[d.getUTCMonth()]}`;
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

/** "Removed for good on 18 Jan" (UTC day of `removed_on`); '' when the date is missing. */
export const removalLine = (iso) => {
  const day = utcDay(iso);
  return day ? `Removed for good on ${day}` : '';
};

/** The toast after an admin's delete: says the hold is real and when it ends. */
export const deletedToast = (email, removedOn) => {
  const day = utcDay(removedOn);
  return `${email} deleted. You can restore them for ${HOLD_DAYS} days${day ? `, until ${day}` : ''}.`;
};

/** True when the typed text is the person's email (case and spaces ignored, as the server does). */
export const sameEmail = (typed, email) => String(typed || '').replace(/\s+/g, '').toLowerCase() === String(email || '').replace(/\s+/g, '').toLowerCase()
  && String(email || '').trim() !== '';

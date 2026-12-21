// Pure helpers for toasts with an Undo button that counts down.

const toMs = (value) => {
  if (value === null || value === undefined || value === '') return null;
  const t = value instanceof Date ? value.getTime() : typeof value === 'number' ? value : new Date(value).getTime();
  return Number.isNaN(t) ? null : t;
};

/** Whole seconds left until `until` (a time, ISO string or ms), counted up so the last one shows as 1; never below 0. */
export const secondsLeft = (until, now = Date.now()) => {
  const end = toMs(until);
  if (end === null) return 0;
  return Math.max(0, Math.ceil((end - now) / 1000));
};

/** "Undo · 8" (just the label without a count). */
export const undoLabel = (label, seconds) => (seconds === null || seconds === undefined ? label : `${label} \u00b7 ${seconds}`);

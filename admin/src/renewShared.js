// Pure helpers for "Renew as before": the button label, the dialog's sentences and the quoted price note.
// Dates are Yangon dates (yangonTime.js); kyat through fmtKs.
import { fmtKs } from './api';
import { planLabel } from './planLabels';
import { fmtDay } from './yangonTime';

const isNumber = (v) => typeof v === 'number' && Number.isFinite(v);
const monthsText = (n) => `${n} ${n === 1 ? 'month' : 'months'}`;
const firstWord = (name) => String(name ?? '').trim().split(/\s+/)[0] || '';

/** True when a row carries an offer (the key may be missing or null: no offer). */
export const hasRenewOffer = (row) => !!row && !!row.renew_as_before;

/** "Renew as before: Plus, 6 months, 30,000 Ks"; no kyat part when the list price is not given (not a super admin). */
export const renewButtonLabel = (offer) => {
  const parts = [planLabel(offer.plan), monthsText(offer.months)];
  if (isNumber(offer.list_price_mmk)) parts.push(fmtKs(offer.list_price_mmk));
  return `Renew as before: ${parts.join(', ')}`;
};

/** "Renew Nandar's Plus for 6 months?" (first name only). */
export const renewTitle = (name, plan, months) => {
  const who = firstWord(name);
  return `Renew ${who ? `${who}'s ` : ''}${planLabel(plan)} for ${monthsText(months)}?`;
};

/** "Ends 21 Jun 2027 (now 21 Dec 2026)": the new end, and what it is now (the current end, or today when not running). */
export const endsLine = (offer, now = new Date()) => `Ends ${fmtDay(offer.new_end)} (now ${fmtDay(offer.current_end || now)})`;

/** "Last time: 27,000 Ks on 21 Jun 2026"; '' without a kyat figure (information only, never filled in). */
export const lastTimeLine = (offer) => (
  isNumber(offer?.last_amount_mmk) ? `Last time: ${fmtKs(offer.last_amount_mmk)} on ${fmtDay(offer.last_paid_at)}` : ''
);

/** "They asked at 7,500 Ks a month (the price in the app then)." only when both prices are known and differ. */
export const quotedLine = (row) => {
  const quoted = row?.quoted_price_mmk;
  const now = row?.price_now_mmk;
  if (!isNumber(quoted) || !isNumber(now) || quoted === now) return '';
  const per = row.billing === 'year' ? 'a year' : 'a month';
  return `They asked at ${fmtKs(quoted)} ${per} (the price in the app then).`;
};

/**
 * The hint under the amount box, from the offer itself (what Renew records for an empty box):
 * "Leave empty to record the list price: 30,000 Ks for 6 months", or without the kyat part when the price is not given.
 */
export const renewAmountHint = (offer) => {
  const months = monthsText(offer.months);
  return isNumber(offer.list_price_mmk)
    ? `Leave empty to record the list price: ${fmtKs(offer.list_price_mmk)} for ${months}`
    : `Leave empty to record today's list price for ${months}`;
};

/** "Use 7,500 Ks". */
export const fillAmountLabel = (n) => `Use ${fmtKs(n)}`;

/**
 * What the quoted price comes to for a renewal of `months`: a monthly price times the months, a yearly price times the
 * years (whole years only). null when it does not work out to a whole figure. Filled into the box only by "Use".
 */
export const quotedTotal = (row, months) => {
  const quoted = row?.quoted_price_mmk;
  if (!isNumber(quoted) || !Number.isInteger(months) || months < 1) return null;
  if (row.billing === 'year') return months % 12 === 0 ? quoted * (months / 12) : null;
  return quoted * months;
};

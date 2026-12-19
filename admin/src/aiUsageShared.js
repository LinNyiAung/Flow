// Pure helpers for the AI usage & costs page.
import { fmtUsd, fmtUsdExact } from './numbers';

/** How many calendar days a 'YYYY-MM-DD' to 'YYYY-MM-DD' range covers (both ends included); null when it is open-ended or invalid. */
export const daysInRange = (start, end) => {
  const parse = (v) => {
    const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(v || '');
    return m ? Date.UTC(Number(m[1]), Number(m[2]) - 1, Number(m[3])) : null;
  };
  const a = parse(start);
  const b = parse(end);
  if (a === null || b === null || b < a) return null;
  return Math.round((b - a) / 86400000) + 1;
};

/** The end date of a range, held back to `today` (YYYY-MM-DD) so days that have not happened yet are not counted. */
export const capEndAtToday = (end, today) => (end && today && end > today ? today : end);

const UNITS = [{ size: 1e9, tag: 'B' }, { size: 1e6, tag: 'M' }, { size: 1e3, tag: 'K' }];

/** 812 -> "812", 812345 -> "812K", 41203118 -> "41.2M" (one decimal under 100, none above, no trailing .0). */
export const compactNumber = (value) => {
  const n = Number(value);
  if (!Number.isFinite(n)) return '0';
  const abs = Math.abs(n);
  if (abs < 1000) return String(Math.round(n));
  for (let i = 0; i < UNITS.length; i += 1) {
    const { size, tag } = UNITS[i];
    if (abs < size) continue;
    const v = n / size;
    const text = Math.abs(v) < 100 ? v.toFixed(1).replace(/\.0$/, '') : String(Math.round(v));
    // 999,950 rounds up to "1000K": say "1M" instead.
    if (Math.abs(Number(text)) >= 1000 && i > 0) return compactNumber(Math.sign(n) * UNITS[i - 1].size);
    return `${text}${tag}`;
  }
  return String(Math.round(n));
};

/** "$0.4321 exactly" when the cost shown with fmtUsd ($0.43) hides digits; null when it already shows them all. */
export const exactCostNote = (value) => {
  const n = Number(value);
  if (!Number.isFinite(n)) return null;
  const shown = Number(fmtUsd(n).replace(/[$,]/g, ''));
  return Math.abs(n - shown) < 0.00005 ? null : `${fmtUsdExact(n)} exactly`;
};

/** "About $10.36 a day" for a total over `days` days; null when the days are not known. */
export const costPerDayNote = (total, days) => (days ? `About ${fmtUsd(Number(total || 0) / days)} a day` : null);

/** "5,356 a day on average" for a count over `days` days; null when the days are not known. */
export const perDayNote = (total, days) => (days ? `${Math.round(Number(total || 0) / days).toLocaleString('en-US')} a day on average` : null);

/** Splits the loaded rows into people (they have a user id) and family books (everything else, including the deleted-family row). */
export const splitUsageRows = (rows) => ({
  people: (rows || []).filter((r) => r.user_id),
  families: (rows || []).filter((r) => !r.user_id),
});

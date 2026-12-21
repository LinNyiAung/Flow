// Helpers for the "Numbers & times" tab: turning a setting's value into what a form box holds and back.
// A "draft" is the raw form state of one setting: a string, or { code: string } for amounts (one per listed currency).
// The currencies of an amounts setting come from the server: s.currencies = [{ code, max }] in list order.

export const currenciesOf = (s) => s.currencies || [];

const sameValue = (a, b) => JSON.stringify(a) === JSON.stringify(b);
export { sameValue };

/** Whether two values of setting `s` are the same. Amounts are compared on the listed currencies only. */
export const sameSetting = (s, a, b) => {
  if (s.kind !== 'amounts') return sameValue(a, b);
  return currenciesOf(s).every(({ code }) => a?.[code] === b?.[code]);
};

export const toDraft = (s, value) => {
  if (s.kind === 'day_list') return value.join(', ');
  if (s.kind === 'amounts') {
    return Object.fromEntries(currenciesOf(s).map(({ code }) => [code, code in value ? String(value[code]) : '']));
  }
  return String(value);
};

// "150,000" -> "150000": commas are removed only where they sit like thousands separators.
const stripGrouping = (text) => (/^\d{1,3}(,\d{3})+(\.\d+)?$/.test(text) ? text.replace(/,/g, '') : text);

/** A plain number text as it reads with thousands separators ("150000" -> "150,000"); anything else comes back as is. */
export const groupDigits = (text) => {
  const t = String(text ?? '');
  const m = /^(\d+)(\.\d*)?$/.exec(t);
  if (!m) return t;
  return `${Number(m[1]).toLocaleString('en-US')}${m[2] || ''}`;
};

/** "09:00" -> "9:00 AM", "21:15" -> "9:15 PM" (anything unreadable comes back as is). */
export const fmtClock = (hhmm) => {
  const m = /^(\d{1,2}):(\d{2})$/.exec(String(hhmm ?? ''));
  if (!m) return String(hhmm ?? '');
  const h = Number(m[1]);
  return `${h % 12 || 12}:${m[2]} ${h < 12 ? 'AM' : 'PM'}`;
};

/**
 * { code: symbol } from the server's currency list (items of /api/currencies); {} for anything else. Used to name the
 * unit of an amount.
 */
export const symbolsOf = (items) => Object.fromEntries(
  (Array.isArray(items) ? items : []).filter((c) => c && c.code && c.symbol).map((c) => [String(c.code).toLowerCase(), String(c.symbol)]),
);

/** The word for a currency's unit: its sign from the list when that is letters ("Ks"), otherwise the code in capitals ("USD", "THB"). */
export const currencyUnit = (code, symbols) => {
  const symbol = symbols?.[code];
  return symbol && /^\p{L}+$/u.test(symbol) ? symbol : code.toUpperCase();
};

/** The word drawn inside a box: "days", "x" for a multiplier, or the currency ("Ks", "USD", "THB"). */
export const unitSuffix = (s, code, symbols) => {
  if (s.kind === 'days') return 'days';
  if (s.kind === 'number') return '×';
  if (s.kind === 'amounts' && code) return currencyUnit(code, symbols);
  return null;
};

const toNumber = (raw) => {
  const t = stripGrouping(String(raw).trim());
  if (!t) return null;
  const n = Number(t);
  return Number.isFinite(n) ? n : null;
};

/** The JSON value of a draft: { value } or { error } (a message for text the person left unreadable). */
export const parseDraft = (s, draft) => {
  if (s.kind === 'days') {
    const t = String(draft).trim();
    return /^\d+$/.test(t) ? { value: Number(t) } : { error: 'Enter a whole number of days' };
  }
  if (s.kind === 'day_list') {
    const parts = String(draft).split(/[\s,]+/).filter(Boolean);
    if (parts.length === 0) return { error: 'Enter the days, like 14, 7, 3, 1' };
    if (!parts.every((p) => /^\d+$/.test(p))) return { error: 'Use whole numbers separated by commas, like 14, 7, 3, 1' };
    return { value: parts.map(Number).sort((a, b) => b - a) };
  }
  if (s.kind === 'number') {
    const n = toNumber(draft);
    return n === null ? { error: 'Enter a number' } : { value: n };
  }
  if (s.kind === 'amounts') {
    // A blank box means "not set": that currency is left out (the server keeps its default for it).
    const out = {};
    for (const { code } of currenciesOf(s)) {
      const text = String(draft[code] ?? '').trim();
      if (!text) continue;
      const n = toNumber(text);
      if (n === null) return { error: `Enter a number for ${code.toUpperCase()}` };
      out[code] = n;
    }
    if (Object.keys(out).length === 0) return { error: 'Enter an amount for at least one currency' };
    return { value: out };
  }
  return { value: draft }; // time: picked from a list
};

const num = (n) => Number(n).toLocaleString('en-US');

/** A value as readable text. */
export const formatValue = (s, value, symbols) => {
  if (s.kind === 'day_list') return value.join(', ');
  if (s.kind === 'amounts') {
    return currenciesOf(s).filter(({ code }) => code in value).map(({ code }) => `${unitSuffix(s, code, symbols)} ${num(value[code])}`).join(' / ');
  }
  if (s.kind === 'days') return `${value} ${value === 1 ? 'day' : 'days'}`;
  if (s.kind === 'number') return `${value}×`;
  if (s.kind === 'time') return fmtClock(value);
  return String(value);
};

/** The allowed range as readable text. */
export const allowedText = (s, symbols) => {
  if (s.kind === 'days') return `Whole days, ${s.min} to ${s.max}`;
  if (s.kind === 'day_list') return `1 to 4 different whole days, each ${s.min} to ${s.max}`;
  if (s.kind === 'number') return `${s.min} to ${s.max}`;
  if (s.kind === 'amounts') {
    const capped = currenciesOf(s).filter((c) => c.max != null);
    if (capped.length === 0) return 'Above 0';
    return `Above 0, at most ${currenciesOf(s).map((c) => `${unitSuffix(s, c.code, symbols)} ${c.max == null ? 'no cap' : num(c.max)}`).join(' / ')}`;
  }
  return `${fmtClock(s.min)} to ${fmtClock(s.max)}, in 15-minute steps`;
};

/** "HH:MM" steps of 15 minutes from min to max inclusive. */
export const timeOptions = (s) => {
  const mins = (t) => Number(t.slice(0, 2)) * 60 + Number(t.slice(3));
  const out = [];
  for (let m = mins(s.min); m <= mins(s.max); m += 15) {
    out.push(`${String(Math.floor(m / 60)).padStart(2, '0')}:${String(m % 60).padStart(2, '0')}`);
  }
  return out;
};

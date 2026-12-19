// How the panel writes counts and dollar amounts. One rule each, used on every page, always with the "en-US" separators
// (a browser set to Myanmar must not write Myanmar digits next to Latin ones).

const num = (v) => (Number.isFinite(Number(v)) ? Number(v) : 0);

/** 1234 -> "1,234". Anything that is not a number counts as 0. */
export const fmtCount = (v) => num(v).toLocaleString('en-US');

/** Dollars as text: "$186.40"; a tiny non-zero amount keeps four decimals so it never shows as "$0.00". */
export const fmtUsd = (v) => {
  const n = num(v);
  const digits = n > 0 && n < 0.01 ? 4 : 2;
  return `$${n.toLocaleString('en-US', { minimumFractionDigits: digits, maximumFractionDigits: digits })}`;
};

/** Dollars to an exact number of decimals ("$0.0042", "$1,234.5000"): for the AI cost columns and the "exactly" note. */
export const fmtUsdExact = (v, digits = 4) =>
  `$${num(v).toLocaleString('en-US', { minimumFractionDigits: digits, maximumFractionDigits: digits })}`;

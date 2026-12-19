// Pure helpers for the Currencies page: the words list, the checks the server also makes (so a mistake is shown before
// sending), reordering and what changed. No React here so each can be tested alone.

export const MAX_WORDS = 20;
export const MAX_WORD_LENGTH = 20;

/** "Ks, kyat\nKS" -> ['ks', 'kyat']: split on commas and new lines, trim, lowercase, drop empties and repeats. */
export const parseAliases = (text) => {
  const out = [];
  String(text ?? '').split(/[,\n\r]+/).forEach((part) => {
    const word = part.trim().toLowerCase();
    if (word && !out.includes(word)) out.push(word);
  });
  return out;
};

/** ['a', 'b'] -> 'a, b' */
export const aliasesText = (list) => (Array.isArray(list) ? list.join(', ') : '');

const textOf = (v) => String(v ?? '').trim();

/**
 * What is wrong with a draft, as { field: message } (empty when fine). `draft` is { code, symbol, name, name_my,
 * decimals, aliases: string[] }. The code and decimals are only checked when adding: they can't be changed later.
 */
export const checkCurrency = (draft, { isNew = false } = {}) => {
  const errors = {};
  if (isNew) {
    if (!/^[A-Za-z]{3}$/.test(textOf(draft.code))) errors.code = 'The code is three letters, like THB.';
    const raw = typeof draft.decimals === 'string' ? draft.decimals.trim() : draft.decimals;
    const n = raw === '' || raw === null || raw === undefined ? NaN : Number(raw);
    if (!Number.isInteger(n) || n < 0 || n > 4) errors.decimals = 'Decimals is a whole number from 0 to 4.';
  }
  const symbol = textOf(draft.symbol);
  if (symbol.length < 1 || symbol.length > 5) errors.symbol = 'The sign is 1 to 5 characters.';
  const name = textOf(draft.name);
  if (name.length < 1 || name.length > 40) errors.name = 'The name is 1 to 40 characters.';
  if (textOf(draft.name_my).length > 40) errors.name_my = 'The Myanmar name is at most 40 characters.';
  const words = Array.isArray(draft.aliases) ? draft.aliases : [];
  if (words.length > MAX_WORDS) errors.aliases = `At most ${MAX_WORDS} words.`;
  else if (words.some((w) => String(w).trim().length > MAX_WORD_LENGTH)) errors.aliases = `A word can be at most ${MAX_WORD_LENGTH} characters.`;
  return errors;
};

/** The codes with `code` moved by `delta` places (-1 earlier, 1 later); unchanged at the ends or for an unknown code. */
export const moveCode = (codes, code, delta) => {
  const from = codes.indexOf(code);
  const to = from + delta;
  if (from < 0 || to < 0 || to >= codes.length) return [...codes];
  const next = [...codes];
  next.splice(from, 1);
  next.splice(to, 0, code);
  return next;
};

const sameList = (a, b) => a.length === b.length && a.every((v, i) => v === b[i]);

/**
 * Only the fields of `draft` that differ from `before`, ready for PATCH. Text is trimmed; the Myanmar name '' means
 * none (null on the server), so '' against null is no change. Words are compared as cleaned lists.
 */
export const currencyChanges = (before, draft) => {
  const changes = {};
  if ('symbol' in draft && textOf(draft.symbol) !== textOf(before.symbol)) changes.symbol = textOf(draft.symbol);
  if ('name' in draft && textOf(draft.name) !== textOf(before.name)) changes.name = textOf(draft.name);
  if ('name_my' in draft && textOf(draft.name_my) !== textOf(before.name_my)) changes.name_my = textOf(draft.name_my);
  if ('aliases' in draft) {
    const next = parseAliases(aliasesText(draft.aliases));
    if (!sameList(next, parseAliases(aliasesText(before.aliases)))) changes.aliases = next;
  }
  if ('active' in draft && Boolean(draft.active) !== Boolean(before.active)) changes.active = Boolean(draft.active);
  return changes;
};

/**
 * The words for a failed currency action. A 409 `alias_taken` names the word and the currency; every other known
 * refusal uses the panel's plain sentence (`textFor`, which is actionErrorMessage); a 422 `bad_aliases`,
 * `no_changes`, `bad_value` or `bad_order` keeps the server's own sentence.
 */
export const currencyErrorText = (err, fallback, textFor) => {
  const detail = err && typeof err === 'object' ? err.detail : null;
  if (detail && typeof detail === 'object' && detail.code === 'alias_taken' && detail.alias && detail.currency) {
    return `"${detail.alias}" already belongs to ${String(detail.currency).toUpperCase()}. One word can only mean one currency.`;
  }
  return textFor(err, fallback);
};

/** Whether a failed write means the list on screen is out of date (the currency is gone). */
export const currencyGone = (err) => !!err && err.status === 404 && err.detail?.code === 'currency_not_found';

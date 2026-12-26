import { describe, it, expect } from 'vitest';
import {
  parseAliases, aliasesText, checkCurrency, moveCode, currencyChanges, currencyErrorText, currencyGone,
} from './currenciesShared';
import { actionErrorMessage } from './refusals';

describe('parseAliases / aliasesText', () => {
  it('splits on commas and new lines, lowercases, drops empties and repeats', () => {
    expect(parseAliases(' Ks, kyat\nKS ,, ')).toEqual(['ks', 'kyat']);
    expect(parseAliases('')).toEqual([]);
    expect(parseAliases(null)).toEqual([]);
  });
  it('joins with a comma and a space', () => {
    expect(aliasesText(['a', 'b'])).toBe('a, b');
    expect(aliasesText(undefined)).toBe('');
  });
});

describe('checkCurrency', () => {
  const good = { code: 'xta', symbol: '$', name: 'Test', name_my: '', decimals: 2, aliases: [] };
  it('accepts a good new draft and a good edit', () => {
    expect(checkCurrency(good, { isNew: true })).toEqual({});
    expect(checkCurrency({ symbol: '$', name: 'Test', aliases: [] }, { isNew: false })).toEqual({});
  });
  it('flags the code, sign and decimals of a bad new draft', () => {
    const e = checkCurrency({ code: 'x1', symbol: '', name: 'n', decimals: 5, aliases: [] }, { isNew: true });
    expect(Object.keys(e).sort()).toEqual(['code', 'decimals', 'symbol']);
  });
  it('does not check the code or decimals when editing', () => {
    const e = checkCurrency({ code: 'x1', symbol: '', name: 'n', decimals: 5, aliases: [] }, { isNew: false });
    expect(Object.keys(e)).toEqual(['symbol']);
  });
  it('treats empty decimals as missing', () => {
    expect(checkCurrency({ ...good, decimals: '' }, { isNew: true }).decimals).toBeTruthy();
    expect(checkCurrency({ ...good, decimals: '2' }, { isNew: true }).decimals).toBeUndefined();
    expect(checkCurrency({ ...good, decimals: '3' }, { isNew: true }).decimals).toBeTruthy();
  });
  it('limits the words and the Myanmar name', () => {
    const many = Array.from({ length: 21 }, (_, i) => `w${i}`);
    expect(checkCurrency({ ...good, aliases: many }, { isNew: true }).aliases).toBeTruthy();
    expect(checkCurrency({ ...good, aliases: ['x'.repeat(21)] }, { isNew: true }).aliases).toBeTruthy();
    expect(checkCurrency({ ...good, aliases: ['x'.repeat(20)] }, { isNew: true }).aliases).toBeUndefined();
    expect(checkCurrency({ ...good, name_my: 'x'.repeat(41) }, { isNew: true }).name_my).toBeTruthy();
    expect(checkCurrency({ ...good, name: 'x'.repeat(41) }, { isNew: true }).name).toBeTruthy();
  });
});

describe('moveCode', () => {
  it('moves one place and stops at the ends', () => {
    expect(moveCode(['mmk', 'usd', 'thb'], 'usd', -1)).toEqual(['usd', 'mmk', 'thb']);
    expect(moveCode(['mmk', 'usd', 'thb'], 'mmk', -1)).toEqual(['mmk', 'usd', 'thb']);
    expect(moveCode(['mmk', 'usd', 'thb'], 'thb', 1)).toEqual(['mmk', 'usd', 'thb']);
    expect(moveCode(['mmk', 'usd', 'thb'], 'mmk', 1)).toEqual(['usd', 'mmk', 'thb']);
  });
  it('leaves an unknown code alone and never changes its input', () => {
    const codes = ['mmk', 'usd'];
    expect(moveCode(codes, 'zzz', 1)).toEqual(['mmk', 'usd']);
    moveCode(codes, 'usd', -1);
    expect(codes).toEqual(['mmk', 'usd']);
  });
});

describe('currencyChanges', () => {
  const before = { symbol: '$', name: 'A', name_my: null, aliases: ['a'], active: true };
  it('is only what changed', () => {
    expect(currencyChanges(before, { symbol: '$', name: 'B', name_my: '', aliases: ['a'], active: true })).toEqual({ name: 'B' });
  });
  it('is empty when nothing changed', () => {
    expect(currencyChanges(before, { symbol: ' $ ', name: 'A', name_my: '  ', aliases: ['a'], active: true })).toEqual({});
  });
  it('sends an empty Myanmar name to clear one, and the cleaned words', () => {
    const withMy = { ...before, name_my: 'ဒေါ်လာ' };
    expect(currencyChanges(withMy, { name_my: '' })).toEqual({ name_my: '' });
    expect(currencyChanges(before, { aliases: [' A ', 'B', 'b'] })).toEqual({ aliases: ['a', 'b'] });
  });
});

describe('currencyErrorText', () => {
  it('names the word and the currency for alias_taken', () => {
    const err = Object.assign(new Error('x'), { status: 409, detail: { code: 'alias_taken', alias: 'ks', currency: 'mmk' } });
    expect(currencyErrorText(err, 'fb', actionErrorMessage)).toContain('"ks" already belongs to MMK');
  });
  it('uses the panel sentence for every other currency refusal', () => {
    const codes = {
      last_active: 'At least one currency must stay on.',
      signup_currency: 'New accounts start in this currency, so it stays on.',
      currency_exists: 'A currency with that code already exists.',
      currency_not_found: 'That currency no longer exists.',
    };
    Object.entries(codes).forEach(([code, text]) => {
      const err = Object.assign(new Error('x'), { status: 409, detail: { code } });
      expect(currencyErrorText(err, 'fb', actionErrorMessage)).toBe(text);
    });
    const sentences = {
      bad_aliases: 'Words: at most 20, each at most 20 characters.',
      no_changes: 'Nothing was changed.',
      bad_value: "That field can't be empty.",
      bad_order: 'The list changed while you were ordering it. Reload and try again.',
    };
    Object.entries(sentences).forEach(([code, text]) => {
      const err = Object.assign(new Error('server words'), { status: 422, detail: { code } });
      expect(currencyErrorText(err, 'fb', actionErrorMessage)).toBe(text);
    });
  });
  it('keeps the error text for an unknown code', () => {
    const err = Object.assign(new Error('server words'), { status: 500, detail: { code: 'mystery' } });
    expect(currencyErrorText(err, 'fb', actionErrorMessage)).toBe('server words');
  });
});

describe('currencyGone', () => {
  it('is true only for a 404 currency_not_found', () => {
    expect(currencyGone({ status: 404, detail: { code: 'currency_not_found' } })).toBe(true);
    expect(currencyGone({ status: 404, detail: { code: 'not_found' } })).toBe(false);
    expect(currencyGone(null)).toBe(false);
  });
});

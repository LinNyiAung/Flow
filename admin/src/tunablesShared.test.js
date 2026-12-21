import { describe, expect, it } from 'vitest';
import { allowedText, currencyUnit, fmtClock, formatValue, groupDigits, parseDraft, symbolsOf, unitSuffix } from './tunablesShared';

const amounts = { key: 'm', kind: 'amounts', currencies: [{ code: 'mmk', max: 100000000 }, { code: 'usd', max: null }] };

describe('fmtClock', () => {
  it('writes 12-hour times', () => {
    expect(fmtClock('09:00')).toBe('9:00 AM');
    expect(fmtClock('00:15')).toBe('12:15 AM');
    expect(fmtClock('12:00')).toBe('12:00 PM');
    expect(fmtClock('21:45')).toBe('9:45 PM');
  });
  it('returns unreadable text as is', () => {
    expect(fmtClock('soon')).toBe('soon');
    expect(fmtClock(null)).toBe('');
  });
});

describe('groupDigits', () => {
  it('adds thousands separators to plain numbers only', () => {
    expect(groupDigits('150000')).toBe('150,000');
    expect(groupDigits('1234.5')).toBe('1,234.5');
    expect(groupDigits('12')).toBe('12');
    expect(groupDigits('')).toBe('');
    expect(groupDigits('12abc')).toBe('12abc');
  });
});

const signs = symbolsOf([
  { code: 'MMK', symbol: 'Ks' }, { code: 'USD', symbol: '$' }, { code: 'THB', symbol: '฿' }, { code: 'XXX', symbol: '' }, null,
]);

describe('symbolsOf and currencyUnit', () => {
  it('maps lowercase codes to signs and skips entries without one', () => {
    expect(signs).toEqual({ mmk: 'Ks', usd: '$', thb: '฿' });
    expect(symbolsOf(undefined)).toEqual({});
  });
  it('uses a letters sign from the list, else the code in capitals', () => {
    expect(currencyUnit('mmk', signs)).toBe('Ks');
    expect(currencyUnit('usd', signs)).toBe('USD');
    expect(currencyUnit('thb', signs)).toBe('THB');
    expect(currencyUnit('mmk')).toBe('MMK');
    expect(currencyUnit('rs', { rs: 'Rs' })).toBe('Rs');
  });
});

describe('unitSuffix', () => {
  it('picks the unit of each kind', () => {
    expect(unitSuffix({ kind: 'days' })).toBe('days');
    expect(unitSuffix({ kind: 'number' })).toBe('×');
    expect(unitSuffix({ kind: 'amounts' }, 'mmk', signs)).toBe('Ks');
    expect(unitSuffix({ kind: 'amounts' }, 'thb', signs)).toBe('THB');
    expect(unitSuffix({ kind: 'day_list' })).toBe(null);
  });
});

describe('parseDraft with separators', () => {
  it('reads a grouped amount and sends the plain number', () => {
    expect(parseDraft(amounts, { mmk: '150,000', usd: '' })).toEqual({ value: { mmk: 150000 } });
  });
  it('still rejects a comma that is not a thousands separator', () => {
    expect(parseDraft(amounts, { mmk: '1,5', usd: '' }).error).toMatch(/MMK/);
  });
  it('leaves other kinds unchanged', () => {
    expect(parseDraft({ kind: 'days' }, '30')).toEqual({ value: 30 });
    expect(parseDraft({ kind: 'number' }, '1.5')).toEqual({ value: 1.5 });
    expect(parseDraft({ kind: 'time' }, '09:00')).toEqual({ value: '09:00' });
  });
});

describe('formatValue and allowedText', () => {
  it('writes times, multipliers and amounts the way the page shows them', () => {
    expect(formatValue({ kind: 'time' }, '09:00')).toBe('9:00 AM');
    expect(formatValue({ kind: 'number' }, 1.5)).toBe('1.5×');
    expect(formatValue(amounts, { mmk: 100000, usd: 100 }, signs)).toBe('Ks 100,000 / USD 100');
    expect(allowedText({ kind: 'time', min: '07:00', max: '21:00' })).toBe('7:00 AM to 9:00 PM, in 15-minute steps');
    expect(allowedText(amounts, signs)).toBe('Above 0, at most Ks 100,000,000 / USD no cap');
  });
});

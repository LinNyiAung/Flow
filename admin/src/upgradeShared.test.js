import { describe, expect, it } from 'vitest';
import { addMonths, fmtInputDay, grantBase, quotedNote } from './upgradeShared';

describe('fmtInputDay', () => {
  it('writes a date input value as day, month, year', () => {
    expect(fmtInputDay('2027-03-18')).toBe('18 Mar 2027');
    expect(fmtInputDay('2026-12-01')).toBe('1 Dec 2026');
  });
  it('gives nothing for a missing or broken value', () => {
    expect(fmtInputDay('')).toBe('');
    expect(fmtInputDay(null)).toBe('');
    expect(fmtInputDay('2027-13-01')).toBe('');
  });
});

describe('addMonths', () => {
  it('adds calendar months', () => {
    expect(addMonths(new Date(2026, 11, 18), 3)).toEqual(new Date(2027, 2, 18));
    expect(addMonths(new Date(2026, 11, 18), 12)).toEqual(new Date(2027, 11, 18));
  });
  it('lands on the last day when the day does not exist', () => {
    expect(addMonths(new Date(2026, 0, 31), 1)).toEqual(new Date(2026, 1, 28));
  });
});

describe('grantBase', () => {
  const now = new Date('2026-12-19T00:00:00Z');
  it('is now without a one-click date', () => {
    expect(grantBase({}, now)).toEqual(now);
  });
  it('is now for a new plan (one-click end is now plus 30 days)', () => {
    const item = { billing: 'month', grant_until: '2027-01-18T00:00:00Z' };
    expect(grantBase(item, now).getTime()).toBe(now.getTime());
  });
  it('is the current end for a renewal', () => {
    const item = { billing: 'year', grant_until: '2028-01-15T00:00:00Z' };
    expect(grantBase(item, now).toISOString()).toBe('2027-01-15T00:00:00.000Z');
  });
});

describe('quotedNote', () => {
  it('wraps a note in curly quotes', () => {
    expect(quotedNote(' Paid with KBZPay. ')).toBe('\u201CPaid with KBZPay.\u201D');
  });
  it('is empty without a note', () => {
    expect(quotedNote(null)).toBe('');
    expect(quotedNote('   ')).toBe('');
  });
});

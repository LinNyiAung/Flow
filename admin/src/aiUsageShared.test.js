import { describe, expect, it } from 'vitest';
import { capEndAtToday, compactNumber, costPerDayNote, daysInRange, exactCostNote, perDayNote, splitUsageRows } from './aiUsageShared';

describe('daysInRange', () => {
  it('counts both end days', () => {
    expect(daysInRange('2026-12-01', '2026-12-18')).toBe(18);
    expect(daysInRange('2026-12-05', '2026-12-05')).toBe(1);
    expect(daysInRange('2026-02-27', '2026-03-02')).toBe(4);
  });
  it('is null when a date is missing, invalid or the range is backwards', () => {
    expect(daysInRange('', '2026-12-18')).toBe(null);
    expect(daysInRange('2026-12-01', '')).toBe(null);
    expect(daysInRange('x', 'y')).toBe(null);
    expect(daysInRange('2026-12-18', '2026-12-01')).toBe(null);
  });
});

describe('capEndAtToday', () => {
  it('holds a future end date back to today', () => {
    expect(capEndAtToday('2026-12-31', '2026-12-19')).toBe('2026-12-19');
    expect(capEndAtToday('2026-12-10', '2026-12-19')).toBe('2026-12-10');
    expect(capEndAtToday('', '2026-12-19')).toBe('');
  });
  it('lets a range that starts in the future count no days', () => {
    expect(daysInRange('2026-12-25', capEndAtToday('2026-12-31', '2026-12-19'))).toBe(null);
  });
});

describe('compactNumber', () => {
  it('keeps small numbers whole', () => {
    expect(compactNumber(0)).toBe('0');
    expect(compactNumber(812)).toBe('812');
  });
  it('shortens thousands, millions and billions', () => {
    expect(compactNumber(1500)).toBe('1.5K');
    expect(compactNumber(812345)).toBe('812K');
    expect(compactNumber(41203118)).toBe('41.2M');
    expect(compactNumber(2000000)).toBe('2M');
    expect(compactNumber(3.4e9)).toBe('3.4B');
  });
  it('does not write 1000K', () => {
    expect(compactNumber(999950)).toBe('1M');
  });
  it('copes with junk', () => {
    expect(compactNumber(undefined)).toBe('0');
    expect(compactNumber('abc')).toBe('0');
  });
});

describe('exactCostNote', () => {
  it('shows the exact cost only when the shown figure hides digits', () => {
    expect(exactCostNote(0.4321)).toBe('$0.4321 exactly');
    expect(exactCostNote(186.4)).toBeNull();   // two decimals show it all
    expect(exactCostNote(0.0042)).toBeNull();   // already shown with four decimals
    expect(exactCostNote(0.5)).toBeNull();
expect(exactCostNote(1234.5678)).toBe('$1,234.5678 exactly');
    expect(exactCostNote(0)).toBeNull();
  });
});

describe('per-day notes', () => {
  it('divides by the days of the range', () => {
    expect(costPerDayNote(186.4, 18)).toBe('About $10.36 a day');
    expect(perDayNote(96412, 18)).toBe('5,356 a day on average');
  });
  it('says nothing without a known range', () => {
    expect(costPerDayNote(186.4, null)).toBe(null);
    expect(perDayNote(5, null)).toBe(null);
  });
});

describe('splitUsageRows', () => {
  it('puts rows with a user id in people and the rest in families', () => {
    const rows = [{ user_id: 'u1' }, { book_id: 'b1' }, {}];
    expect(splitUsageRows(rows)).toEqual({ people: [{ user_id: 'u1' }], families: [{ book_id: 'b1' }, {}] });
    expect(splitUsageRows(undefined)).toEqual({ people: [], families: [] });
  });
});

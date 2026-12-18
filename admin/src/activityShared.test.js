import { describe, it, expect } from 'vitest';
import { actionName, actionTone, adminInitial, dayHeading, dayKey, fmtClockSeconds, groupByDay } from './activityShared';

// 18 Dec 2026, 12:00 in Yangon (UTC+6:30) is 05:30 UTC.
const NOW = new Date('2026-12-18T05:30:00Z');

describe('actionName', () => {
  it('uses the log names', () => {
    expect(actionName('plans_update')).toBe('Plans changed');
    expect(actionName('user_suspended')).toBe('User suspended');
  });
  it('falls back to plain words', () => {
    expect(actionName('something_new_happened')).toBe('Something new happened');
    expect(actionName('')).toBe('');
    expect(actionName(null)).toBe('');
  });
});

describe('adminInitial', () => {
  it('takes the first letter', () => {
    expect(adminInitial('su@x.com')).toBe('S');
    expect(adminInitial('')).toBe('?');
    expect(adminInitial(undefined)).toBe('?');
  });
});

describe('dayKey', () => {
  it('uses the Yangon day, not the UTC day', () => {
    expect(dayKey('2026-12-17T18:00:00Z')).toBe('2026-12-18');   // 00:30 on the 18th in Yangon
    expect(dayKey('2026-12-17T17:00:00Z')).toBe('2026-12-17');
    expect(dayKey(null)).toBe('');
    expect(dayKey('nope')).toBe('');
  });
});

describe('dayHeading', () => {
  it('says Today and Yesterday', () => {
    expect(dayHeading('2026-12-18T03:12:00Z', NOW)).toBe('Today, 18 December');
    expect(dayHeading('2026-12-17T03:12:00Z', NOW)).toBe('Yesterday, 17 December');
  });
  it('names the weekday for older days', () => {
    expect(dayHeading('2026-12-12T03:00:00Z', NOW)).toBe('Saturday, 12 December');
  });
  it('adds the year for another year', () => {
    expect(dayHeading('2025-12-12T03:00:00Z', NOW)).toBe('Friday, 12 December 2025');
  });
  it('copes with no date', () => {
    expect(dayHeading(null, NOW)).toBe('No date');
  });
});

describe('fmtClockSeconds', () => {
  it('writes a 12-hour time with seconds in Yangon', () => {
    expect(fmtClockSeconds('2026-12-18T05:12:05Z')).toBe('11:42:05 AM');
    expect(fmtClockSeconds('2026-12-17T17:30:00Z')).toBe('12:00:00 AM');
    expect(fmtClockSeconds('')).toBe('');
  });
});

describe('groupByDay', () => {
  it('groups runs of one day and keeps the order', () => {
    const rows = [
      { id: 1, timestamp: '2026-12-18T05:00:00Z' },
      { id: 2, timestamp: '2026-12-18T01:00:00Z' },
      { id: 3, timestamp: '2026-12-17T05:00:00Z' },
    ];
    const g = groupByDay(rows, NOW);
    expect(g.map((x) => x.heading)).toEqual(['Today, 18 December', 'Yesterday, 17 December']);
    expect(g[0].rows.map((r) => r.id)).toEqual([1, 2]);
  });
  it('copes with nothing', () => {
    expect(groupByDay([], NOW)).toEqual([]);
    expect(groupByDay(undefined, NOW)).toEqual([]);
  });
});

describe('actionTone', () => {
  it('marks removals and refusals red', () => {
    expect(actionTone('deleted_user')).toBe('red');
    expect(actionTone('admin_login_failed')).toBe('red');
    expect(actionTone('plans_update')).toBe('jade');
    expect(actionTone(undefined)).toBe('jade');
  });
});

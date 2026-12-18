import { describe, it, expect } from 'vitest';
import { greetingFor, yangonHour, fmtYangonDay, fmtDay, fmtDayMonth, fmtRelativeDay, fmtTime, fmtWhen, fmtAgo, dayHeading, dayKey, fmtClockSeconds, fmtLongDay, fmtYangonSchedule, fmtYangonWeekdayDay } from './yangonTime';

// Yangon is UTC+6:30, so Yangon midnight on 19 Dec 2026 is 2026-12-18T17:30:00Z.
const NOW = new Date('2026-12-19T05:00:00Z');   // 19 Dec 2026, 11:30 AM in Yangon

describe('fmtDay', () => {
  it('writes day, short month and year in Yangon time', () => {
    expect(fmtDay('2026-03-03T08:00:00Z')).toBe('3 Mar 2026');
    expect(fmtDay(new Date('2026-09-30T18:00:00Z'))).toBe('1 Oct 2026');   // already 1 Oct in Yangon
    expect(fmtDay('2026-09-05T00:00:00Z')).toBe('5 Sep 2026');
  });
  it('gives a dash for nothing or rubbish', () => {
    expect(fmtDay(null)).toBe('—');
    expect(fmtDay(undefined)).toBe('—');
    expect(fmtDay('')).toBe('—');
    expect(fmtDay('not a date')).toBe('—');
  });
});

describe('fmtRelativeDay', () => {
  it('says Today and Yesterday by the Yangon calendar day', () => {
    expect(fmtRelativeDay('2026-12-19T00:00:00Z', NOW)).toBe('Today');
    expect(fmtRelativeDay('2026-12-18T17:29:59Z', NOW)).toBe('Yesterday');   // 23:59:59 on 18 Dec in Yangon
    expect(fmtRelativeDay('2026-12-18T17:30:00Z', NOW)).toBe('Today');       // Yangon midnight
    expect(fmtRelativeDay('2026-12-17T17:30:00Z', NOW)).toBe('Yesterday');
  });
  it('crosses midnight in Yangon, not in UTC', () => {
    const late = new Date('2026-12-18T18:00:00Z');   // 00:30 on 19 Dec in Yangon, still 18 Dec in UTC
    expect(fmtRelativeDay('2026-12-18T20:00:00Z', late)).toBe('Today');
    expect(fmtRelativeDay('2026-12-18T10:00:00Z', late)).toBe('Yesterday');
  });
  it('drops the year in the same year', () => {
    expect(fmtRelativeDay('2026-12-16T08:00:00Z', NOW)).toBe('16 Dec');
    expect(fmtRelativeDay('2026-01-02T08:00:00Z', NOW)).toBe('2 Jan');
  });
  it('keeps the year for another year', () => {
    expect(fmtRelativeDay('2025-12-16T08:00:00Z', NOW)).toBe('16 Dec 2025');
    expect(fmtRelativeDay('2027-03-03T08:00:00Z', NOW)).toBe('3 Mar 2027');
  });
  it('treats New Year in Yangon time', () => {
    const jan1 = new Date('2026-12-31T17:45:00Z');   // 1 Jan 2027 in Yangon
    expect(fmtRelativeDay('2026-12-31T10:00:00Z', jan1)).toBe('Yesterday');
    expect(fmtRelativeDay('2026-12-30T10:00:00Z', jan1)).toBe('30 Dec 2026');
  });
  it('gives a dash for nothing', () => {
    expect(fmtRelativeDay(null, NOW)).toBe('—');
    expect(fmtRelativeDay('nope', NOW)).toBe('—');
  });
});

describe('fmtTime and fmtWhen', () => {
  it('writes the Yangon clock with AM / PM', () => {
    expect(fmtTime('2026-12-19T01:01:00Z')).toBe('7:31 AM');
    expect(fmtTime('2026-12-18T17:30:00Z')).toBe('12:00 AM');
    expect(fmtTime('2026-12-19T06:00:00Z')).toBe('12:30 PM');
    expect(fmtTime('2026-12-19T15:45:00Z')).toBe('10:15 PM');
    expect(fmtTime(null)).toBe('—');
  });
  it('joins the day and the time', () => {
    expect(fmtWhen('2026-12-19T01:01:00Z', NOW)).toBe('Today, 7:31 AM');
    expect(fmtWhen('2026-12-18T04:00:00Z', NOW)).toBe('Yesterday, 10:30 AM');
    expect(fmtWhen('2026-12-12T03:44:00Z', NOW)).toBe('12 Dec, 10:14 AM');
    expect(fmtWhen('2025-12-12T03:44:00Z', NOW)).toBe('12 Dec 2025, 10:14 AM');
    expect(fmtWhen(null, NOW)).toBe('—');
  });
});

describe('fmtAgo', () => {
  it('counts minutes, then hours, inside a day', () => {
    expect(fmtAgo('2026-12-19T04:59:40Z', NOW)).toBe('Just now');
    expect(fmtAgo('2026-12-19T04:59:00Z', NOW)).toBe('1 min ago');
    expect(fmtAgo('2026-12-19T04:20:00Z', NOW)).toBe('40 min ago');
    expect(fmtAgo('2026-12-19T00:00:00Z', NOW)).toBe('5 h ago');
  });
  it('falls back to days', () => {
    expect(fmtAgo('2026-12-18T05:00:00Z', NOW)).toBe('Yesterday');
    expect(fmtAgo('2026-12-17T05:00:00Z', NOW)).toBe('2 days ago');
    expect(fmtAgo('2026-12-10T05:00:00Z', NOW)).toBe('10 Dec');
    expect(fmtAgo(null, NOW)).toBe('—');
  });
});

describe('greetingFor', () => {
  it('follows the hour', () => {
    expect(greetingFor(0)).toBe('Good morning');
    expect(greetingFor(11)).toBe('Good morning');
    expect(greetingFor(12)).toBe('Good afternoon');
    expect(greetingFor(16)).toBe('Good afternoon');
    expect(greetingFor(17)).toBe('Good evening');
    expect(greetingFor(23)).toBe('Good evening');
  });
});

describe('Yangon clock', () => {
  it('reads the hour in Yangon (UTC+6:30)', () => {
    expect(yangonHour(new Date('2026-12-18T00:00:00Z'))).toBe(6);
    expect(yangonHour(new Date('2026-12-18T17:45:00Z'))).toBe(0);
  });
  it('writes the day', () => {
    expect(fmtYangonDay(new Date('2026-12-18T08:00:00Z'))).toBe('Friday, 18 December');
  });
});

// 18 Dec 2026, 12:00 in Yangon (UTC+6:30) is 05:30 UTC.
const NOON_18 = new Date('2026-12-18T05:30:00Z');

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
    expect(dayHeading('2026-12-18T03:12:00Z', NOON_18)).toBe('Today, 18 December');
    expect(dayHeading('2026-12-17T03:12:00Z', NOON_18)).toBe('Yesterday, 17 December');
  });
  it('names the weekday for older days', () => {
    expect(dayHeading('2026-12-12T03:00:00Z', NOON_18)).toBe('Saturday, 12 December');
  });
  it('adds the year for another year', () => {
    expect(dayHeading('2025-12-12T03:00:00Z', NOON_18)).toBe('Friday, 12 December 2025');
  });
  it('copes with no date', () => {
    expect(dayHeading(null, NOON_18)).toBe('No date');
  });
});

describe('fmtClockSeconds', () => {
  it('writes a 12-hour time with seconds in Yangon', () => {
    expect(fmtClockSeconds('2026-12-18T05:12:05Z')).toBe('11:42:05 AM');
    expect(fmtClockSeconds('2026-12-17T17:30:00Z')).toBe('12:00:00 AM');
    expect(fmtClockSeconds('')).toBe('');
  });
});

describe('fmtLongDay', () => {
  it('writes the month in full, in Yangon time', () => {
    expect(fmtLongDay('2027-03-03T10:00:00Z')).toBe('3 March 2027');
    expect(fmtLongDay('2026-12-31T18:00:00Z')).toBe('1 January 2027');   // past midnight in Yangon
    expect(fmtLongDay(null)).toBe('—');
    expect(fmtLongDay('nope')).toBe('—');
  });
});

describe('Yangon schedule text', () => {
  it('reads the Yangon day and clock (UTC+6:30)', () => {
    // 11:30 UTC on Fri 18 Dec 2026 is 18:00 in Yangon.
    expect(fmtYangonWeekdayDay('2026-12-18T11:30:00Z')).toBe('Fri 18 Dec');
    expect(fmtYangonSchedule('2026-12-18T11:30:00Z')).toBe('Fri 18 Dec, 6:00 PM');
  });
  it('moves to the next Yangon day after 17:30 UTC', () => {
    expect(fmtYangonSchedule('2026-12-18T18:00:00Z')).toBe('Sat 19 Dec, 12:30 AM');
  });
  it('is empty without a valid time', () => {
    expect(fmtYangonSchedule(null)).toBe('');
    expect(fmtYangonSchedule('nope')).toBe('');
    expect(fmtYangonWeekdayDay('')).toBe('');
  });
  it('always writes Sep, never Sept', () => {
    expect(fmtYangonWeekdayDay('2026-09-10T05:00:00Z')).toBe('Thu 10 Sep');
  });
});

describe('fmtDayMonth', () => {
  it('writes day and short month without a year, in Yangon time', () => {
    expect(fmtDayMonth('2026-12-17T18:00:00Z')).toBe('18 Dec');   // already the 18th in Yangon
    expect(fmtDayMonth('2026-09-05T00:00:00Z')).toBe('5 Sep');
    expect(fmtDayMonth(null)).toBe('—');
  });
});

import { describe, expect, it } from 'vitest';
import { fmtNum, fmtYangonSchedule, fmtYangonWeekdayDay, targetLabel, typeLabel } from './broadcastShared';

describe('labels', () => {
  it('uses the design words', () => {
    expect(targetLabel('all')).toBe('Everyone');
    expect(targetLabel('paid')).toBe('Paid');
    expect(typeLabel('system_broadcast')).toBe('System message');
    expect(typeLabel('admin_announcement')).toBe('Announcement');
  });
  it('shows an unknown value as it is', () => {
    expect(targetLabel('vip')).toBe('vip');
  });
});

describe('fmtNum', () => {
  it('treats a missing number as zero', () => {
    expect(fmtNum(undefined)).toBe('0');
    expect(fmtNum(null)).toBe('0');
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
});

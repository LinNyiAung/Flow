import { describe, it, expect } from 'vitest';
import { greetingFor, yangonHour, fmtYangonDay } from './yangonTime';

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

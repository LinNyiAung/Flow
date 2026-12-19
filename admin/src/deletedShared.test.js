import { describe, expect, it } from 'vitest';
import {
  daysLeftText, daysTone, deletedByText, deletedToast, removalLine, sameEmail, utcDay,
} from './deletedShared';

describe('daysLeftText', () => {
  it('says Today, 1 day or N days', () => {
    expect(daysLeftText(0)).toBe('Today');
    expect(daysLeftText(1)).toBe('1 day');
    expect(daysLeftText(29)).toBe('29 days');
    expect(daysLeftText(30)).toBe('30 days');
  });
  it('treats a missing or negative number as Today', () => {
    expect(daysLeftText(-2)).toBe('Today');
    expect(daysLeftText(undefined)).toBe('Today');
  });
});

describe('daysTone', () => {
  it('is gold at 7 days or fewer', () => {
    expect(daysTone(7)).toBe('gold');
    expect(daysTone(0)).toBe('gold');
    expect(daysTone(8)).toBe('ink');
  });
});

describe('deletedByText', () => {
  it('prefers the name, then the email, then a removed admin', () => {
    expect(deletedByText({ deleted_by: null })).toBe('a removed admin');
    expect(deletedByText({})).toBe('a removed admin');
    expect(deletedByText({ deleted_by: { name: 'Su Myat', email: 'x' } })).toBe('Su Myat');
    expect(deletedByText({ deleted_by: { name: '', email: 'su@x.com' } })).toBe('su@x.com');
    expect(deletedByText({ deleted_by: { name: null, email: null } })).toBe('a removed admin');
  });
});

describe('dates use the UTC day, as the Activity log does', () => {
  it('removalLine', () => {
    expect(removalLine('2027-01-18T05:00:00Z')).toBe('Removed for good on 18 Jan');
    expect(removalLine(null)).toBe('');
  });
  it('is the UTC day even when Yangon is already on the next day', () => {
    // 18:00 UTC on 18 Jan is 00:30 on 19 Jan in Yangon; the log says 2027-01-18.
    expect(utcDay('2027-01-18T18:00:00+00:00')).toBe('18 Jan');
    expect(utcDay('2027-01-18T23:59:59.999999+00:00')).toBe('18 Jan');
  });
  it('is empty for nothing or rubbish', () => {
    expect(utcDay('')).toBe('');
    expect(utcDay('not a date')).toBe('');
  });
});

describe('deletedToast', () => {
  it('names the 30 days and the end date', () => {
    expect(deletedToast('a@b.com', '2027-01-18T05:00:00Z')).toBe('a@b.com deleted. You can restore them for 30 days, until 18 Jan.');
    expect(deletedToast('a@b.com', null)).toBe('a@b.com deleted. You can restore them for 30 days.');
  });
});

describe('sameEmail', () => {
  it('ignores case and spaces like the server', () => {
    expect(sameEmail(' Su@X.com ', 'su@x.com')).toBe(true);
    expect(sameEmail('su @x.com', 'su@x.com')).toBe(true);
    expect(sameEmail('su@y.com', 'su@x.com')).toBe(false);
    expect(sameEmail('', '')).toBe(false);
  });
});

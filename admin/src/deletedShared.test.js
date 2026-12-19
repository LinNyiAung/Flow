import { describe, expect, it } from 'vitest';
import {
  daysLeftText, daysTone, deletedByText, deletedToast, removalLine, sameEmail, stateMovedOn, yangonDay,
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

describe('dates use the Yangon day, as the Activity log does', () => {
  it('removalLine', () => {
    expect(removalLine('2027-01-18T05:00:00Z')).toBe('Removed for good on 18 Jan');
    expect(removalLine(null)).toBe('');
  });
  it('is the Yangon day when it is already the next day there', () => {
    // 18:00 UTC on 18 Jan is 00:30 on 19 Jan in Yangon (UTC+6:30).
    expect(yangonDay('2027-01-18T18:00:00+00:00')).toBe('19 Jan');
    expect(yangonDay('2027-01-18T17:29:59+00:00')).toBe('18 Jan');
  });
  it('is empty for nothing or rubbish', () => {
    expect(yangonDay('')).toBe('');
    expect(yangonDay(null)).toBe('');
    expect(yangonDay('not a date')).toBe('');
  });
});

describe('deletedToast', () => {
  it('names the 30 days and the end date', () => {
    expect(deletedToast('a@b.com', '2027-01-18T05:00:00Z')).toBe('a@b.com deleted. You can restore them for 30 days, until 18 Jan.');
    expect(deletedToast('a@b.com', null)).toBe('a@b.com deleted. You can restore them for 30 days.');
  });
});

describe('stateMovedOn', () => {
  it('is true for 404 and for a 409 that says they are not held', () => {
    expect(stateMovedOn({ status: 404, detail: { code: 'not_found' } })).toBe(true);
    expect(stateMovedOn({ status: 404, detail: 'User not found' })).toBe(true);
    expect(stateMovedOn({ status: 409, detail: { code: 'not_deleted' } })).toBe(true);
    expect(stateMovedOn({ status: 409, detail: { code: 'already_deleted' } })).toBe(true);
  });
  it('is false for a wrong typed email and for other failures', () => {
    expect(stateMovedOn({ status: 409, detail: { code: 'confirm_mismatch' } })).toBe(false);
    expect(stateMovedOn({ status: 500, detail: null })).toBe(false);
    expect(stateMovedOn(new TypeError('network'))).toBe(false);
    expect(stateMovedOn(null)).toBe(false);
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

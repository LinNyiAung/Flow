import { describe, expect, it } from 'vitest';
import { ApiError } from './api';
import {
  canRegenerate, canReleaseStuck, emailInitials, initials, minutesSince, minutesText, peopleCount,
  personInitials, tagTone, trialEndAfter, trialRunning,
} from './people';
import { actionErrorMessage, refusalText } from './refusals';

describe('tagTone', () => {
  it('keeps the five tones and turns anything else grey', () => {
    expect(tagTone('gold')).toBe('gold');
    expect(tagTone('jade')).toBe('jade');
    expect(tagTone('pink')).toBe('grey');
    expect(tagTone(undefined)).toBe('grey');
  });
});

describe('peopleCount', () => {
  it('says person or people with thousands separated', () => {
    expect(peopleCount(1)).toBe('1 person');
    expect(peopleCount(0)).toBe('0 people');
    expect(peopleCount(12480)).toBe('12,480 people');
  });
});

describe('trialEndAfter', () => {
  it('adds whole days to the old end', () => {
    expect(trialEndAfter('2026-12-20T10:00:00Z', 14).toISOString()).toBe('2027-01-03T10:00:00.000Z');
  });
});

describe('trialRunning', () => {
  const now = Date.parse('2026-12-19T10:00:00Z');
  it('is true only while the trial end is ahead', () => {
    expect(trialRunning('2026-12-20T10:00:00Z', now)).toBe(true);
    expect(trialRunning('2026-12-19T09:00:00Z', now)).toBe(false);
    expect(trialRunning(null, now)).toBe(false);
    expect(trialRunning('nonsense', now)).toBe(false);
  });
});

describe('minutes and Fix it', () => {
  const now = Date.parse('2026-12-19T10:00:00Z');
  const ago = (min) => new Date(now - min * 60000).toISOString();
  it('counts whole minutes', () => {
    expect(minutesSince(ago(6), now)).toBe(6);
    expect(minutesSince(ago(-3), now)).toBe(0);
    expect(minutesSince('nonsense', now)).toBe(0);
    expect(minutesText(1)).toBe('1 minute');
    expect(minutesText(6)).toBe('6 minutes');
  });
  it('releases a report only after 5 minutes', () => {
    expect(canReleaseStuck({ stuck_report_since: ago(4) }, now)).toBe(false);
    expect(canReleaseStuck({ stuck_report_since: ago(5) }, now)).toBe(true);
    expect(canReleaseStuck({ stuck_report_since: ago(6) }, now)).toBe(true);
    expect(canReleaseStuck({ stuck_report_since: null }, now)).toBe(false);
    expect(canReleaseStuck(undefined, now)).toBe(false);
  });
  it('writes the insight again only once the day limit has passed', () => {
    expect(canRegenerate({ insight_regenerate_after: new Date(now + 60000).toISOString() }, now)).toBe(false);
    expect(canRegenerate({ insight_regenerate_after: new Date(now - 60000).toISOString() }, now)).toBe(true);
    expect(canRegenerate({ insight_regenerate_after: null }, now)).toBe(true);
    expect(canRegenerate(undefined, now)).toBe(true);
  });
});

describe('refusals in plain English', () => {
  const conflict = (code, extra = {}) => new ApiError('server text', 409, { code, message: 'server text', ...extra });
  it('turns every known 409 code into a sentence', () => {
    ['plan_locked', 'cost_cap', 'too_soon', 'no_book', 'user_suspended', 'reports_paused', 'still_running', 'nothing_stuck',
      'would_downgrade', 'changed', 'not_paid', 'lifetime', 'no_trial', 'not_locked'].forEach((code) => {
      expect(actionErrorMessage(conflict(code))).toBe(refusalText(code));
      expect(refusalText(code)).not.toBe('Something went wrong');
    });
  });
  it('says when too_soon can be tried again', () => {
    const err = conflict('too_soon', { retry_at: '2026-12-20T10:00:00Z' });
    expect(actionErrorMessage(err, 'x', (v) => `20 Dec (${v})`)).toBe(
      'Their insight was already rewritten in the last 24 hours. Try again after 20 Dec (2026-12-20T10:00:00Z).',
    );
  });
  it('keeps the server message for an unknown code and a plain error', () => {
    expect(actionErrorMessage(conflict('brand_new'))).toBe('server text');
    expect(actionErrorMessage(new Error('Network down'))).toBe('Network down');
    expect(actionErrorMessage(null, 'fallback')).toBe('fallback');
    expect(refusalText('brand_new', 'fb')).toBe('fb');
  });
});

describe('initials', () => {
  it('uses the first letters of the first two words', () => {
    expect(initials('Lin Nyi Aung')).toBe('LN');
    expect(initials('su myat')).toBe('SM');
  });
  it('uses two letters of a single word', () => {
    expect(initials('  Htet  ')).toBe('HT');
    expect(initials('Su')).toBe('SU');
    expect(initials('A')).toBe('A');
  });
  it('gives ? for nothing', () => {
    expect(initials('')).toBe('?');
    expect(initials('   ')).toBe('?');
    expect(initials(null)).toBe('?');
    expect(initials(undefined)).toBe('?');
  });
  it('never splits a character in half', () => {
    expect(initials('\u{1F600}x y')).toBe('\u{1F600}Y');
  });
});

describe('emailInitials', () => {
  it('uses the words of the part before the @', () => {
    expect(emailInitials('lin.nyi@x.com')).toBe('LN');
    expect(emailInitials('su_myat@x.com')).toBe('SM');
  });
  it('uses two letters of a single word', () => expect(emailInitials('lin@x.com')).toBe('LI'));
  it('gives ? for nothing', () => {
    expect(emailInitials('')).toBe('?');
    expect(emailInitials(null)).toBe('?');
    expect(emailInitials('@x.com')).toBe('?');
  });
});

describe('personInitials', () => {
  it('prefers the name', () => expect(personInitials('Aye Chan', 'zz@x.com')).toBe('AC'));
  it('falls back to the email when there is no name', () => {
    expect(personInitials('', 'lin.nyi@x.com')).toBe('LN');
    expect(personInitials(null, 'lin@x.com')).toBe('LI');
    expect(personInitials('  ', null)).toBe('?');
  });
});

import { describe, expect, it } from 'vitest';
import { ApiError } from './api';
import {
  EXPORT_COLUMNS, bulkResultText, canRegenerate, canReleaseStuck, csvFallbackName, emailInitials, exportFilterLines,
  filenameFromDisposition, groupFailures, initials, listFilterParams, minutesSince, minutesText, peopleCount,
  personInitials, selectedText, tagTone, tagsById, toPeople, trialEndAfter, trialRunning, yangonTomorrow,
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

describe('selectedText and toPeople', () => {
  it('counts the ticked people', () => {
    expect(selectedText(3)).toBe('3 selected');
    expect(toPeople('Send to', 1)).toBe('Send to 1 person');
    expect(toPeople('Send to', 12)).toBe('Send to 12 people');
  });
});

describe('bulkResultText', () => {
  it('says how many were done and how many were not', () => {
    expect(bulkResultText({ done: [1, 2], failed: [] })).toBe('Done for 2 people.');
    expect(bulkResultText({ done: [1], failed: [{}, {}] })).toBe('Done for 1 person. 2 not changed.');
    expect(bulkResultText({ done: [], failed: [{}] })).toBe('Nothing changed.');
    expect(bulkResultText({ done: [], failed: [] })).toBe('Nothing changed.');
  });
});

describe('groupFailures', () => {
  const failed = [
    { id: 'a', reason: 'would_downgrade', message: 'server text' },
    { id: 'b', reason: 'user_suspended', message: 'suspended' },
    { id: 'c', reason: 'would_downgrade', message: 'server text' },
    { id: 'd', reason: 'odd_code', message: 'Odd thing happened' },
  ];
  it('groups by reason in first-seen order and names people from the list', () => {
    const text = (code, fallback) => (code === 'would_downgrade' ? 'Higher plan' : fallback);
    const groups = groupFailures(failed, { a: 'Ko Ko', c: 'Su Su' }, text);
    expect(groups.map((g) => g.reason)).toEqual(['would_downgrade', 'user_suspended', 'odd_code']);
    expect(groups[0]).toEqual({ reason: 'would_downgrade', text: 'Higher plan', people: ['Ko Ko', 'Su Su'] });
    expect(groups[1].people).toEqual(['b']);       // not on screen: the id
    expect(groups[2].text).toBe('Odd thing happened');
  });
  it('gives [] for nothing', () => expect(groupFailures([])).toEqual([]));
});

describe('listFilterParams', () => {
  it('keeps only the five list filters and drops empty ones', () => {
    expect(listFilterParams({ search: ' ko ', subscription_type: 'plus', status: '', tag: 'vip', sort: 'oldest' }))
      .toEqual({ search: 'ko', subscription_type: 'plus', tag: 'vip' });
    expect(listFilterParams({})).toEqual({});
    expect(listFilterParams()).toEqual({});
  });
  it('passes a saved group id and leaves an empty group out (no filter)', () => {
    expect(listFilterParams({ group: 'g1', tag: '' })).toEqual({ group: 'g1' });
    expect(listFilterParams({ group: '' })).toEqual({});
  });
});

describe('filenameFromDisposition', () => {
  it('reads the file name or falls back', () => {
    expect(filenameFromDisposition('attachment; filename="toe-pwar-users-2026-12-19.csv"', 'x.csv'))
      .toBe('toe-pwar-users-2026-12-19.csv');
    expect(filenameFromDisposition('attachment; filename=plain.csv', 'x.csv')).toBe('plain.csv');
    expect(filenameFromDisposition(null, 'x.csv')).toBe('x.csv');
    expect(filenameFromDisposition('attachment', 'x.csv')).toBe('x.csv');
    expect(filenameFromDisposition('attachment; filename="../evil.csv"', 'x.csv')).toBe('x.csv');
  });
});

describe('Yangon dates', () => {
  it('names the CSV by the Yangon date', () => {
    // 18:00 UTC on 19 Dec is 00:30 on 20 Dec in Yangon.
    expect(csvFallbackName(Date.UTC(2026, 11, 19, 18, 0))).toBe('toe-pwar-users-2026-12-20.csv');
    expect(csvFallbackName(Date.UTC(2026, 11, 19, 10, 0))).toBe('toe-pwar-users-2026-12-19.csv');
  });
  it('gives the next Yangon day for a bulk gift', () => {
    expect(yangonTomorrow(Date.UTC(2026, 11, 19, 10, 0))).toBe('2026-12-20');
    expect(yangonTomorrow(Date.UTC(2026, 11, 19, 18, 0))).toBe('2026-12-21');
  });
});

describe('exportFilterLines', () => {
  it('lists what the list is filtered by', () => {
    expect(exportFilterLines({ search: 'ko', subscription_type: 'plus', status: 'suspended', tag: 'vip' }, { vip: { name: 'VIP' } }))
      .toEqual(['Search: "ko"', 'Plan: Plus', 'Suspended only', 'Tag: VIP']);
  });
  it('is empty with no filters', () => {
    expect(exportFilterLines({ search: '', subscription_type: '', status: '', tag: '' })).toEqual([]);
  });
  it('falls back to the tag id when the tag is not known', () => {
    expect(exportFilterLines({ tag: 'gone' }, {})).toEqual(['Tag: gone']);
  });
  it('names the saved group, or says it was deleted', () => {
    expect(exportFilterLines({ group: 'g1' }, {}, { g1: 'Plus soon' })).toEqual(['Saved group: Plus soon']);
    expect(exportFilterLines({ group: 'g2' }, {}, {})).toEqual(['Saved group: Deleted group']);
  });
});

describe('tagsById and EXPORT_COLUMNS', () => {
  it('indexes tags by id', () => expect(tagsById([{ id: 'a', name: 'A' }])).toEqual({ a: { id: 'a', name: 'A' } }));
  it('lists the twelve CSV columns', () => expect(EXPORT_COLUMNS).toHaveLength(12));
});

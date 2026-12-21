import { describe, it, expect } from 'vitest';
import {
  FIELD_DEFS, FIELD_ORDER, audienceText, blankRule, buildRules, draftFromGroup, draftProblems, lastUsedText, matchText,
  ruleForField, ruleHint, ruleText, scheduledNote,
} from './groupsShared';

describe('ruleText', () => {
  it('writes the rules as one line', () => {
    expect(ruleText([{ field: 'plan', op: 'is', value: 'plus' }, { field: 'plan_ends', op: 'within_days', value: 7 }], {}))
      .toBe('Plan is Plus · ends within 7 days');
  });

  it('names a tag by its name and reads a missing one as Deleted tag', () => {
    expect(ruleText([{ field: 'tag', op: 'has', value: 'vip' }], { vip: 'VIP' })).toBe('Tag is VIP');
    expect(ruleText([{ field: 'tag', op: 'has', value: 'gone' }], {})).toBe('Tag is Deleted tag');
    expect(ruleText([{ field: 'tag', op: 'has_not', value: 'gone' }], {})).toBe('Tag is not Deleted tag');
  });

  it('covers every field', () => {
    expect(ruleText([{ field: 'last_active', op: 'never', value: null }], {})).toBe('Never active');
    expect(ruleText([
      { field: 'plan', op: 'is_not', value: 'free' },
      { field: 'joined', op: 'within_days', value: 1 },
      { field: 'last_active', op: 'more_than_days', value: 30 },
      { field: 'language', op: 'is', value: 'my' },
      { field: 'currency', op: 'is', value: 'mmk' },
      { field: 'family', op: 'in_one', value: null },
      { field: 'hit_limit', op: 'this_period', value: 'any' },
      { field: 'entries', op: 'at_least', value: 1000 },
    ], {})).toBe('Plan is not Free · joined within 1 day · last active more than 30 days ago · language is Myanmar · currency is MMK · in a family · hit any limit this period · has 1,000+ entries');
    expect(ruleText([{ field: 'family', op: 'in_none', value: null }, { field: 'entries', op: 'fewer_than', value: 5 },
      { field: 'hit_limit', op: 'this_period', value: 'chat_advanced' }], {}))
      .toBe('Not in a family · has fewer than 5 entries · hit advanced chat limit this period');
  });

  it('says nothing for no rules', () => {
    expect(ruleText([], {})).toBe('');
    expect(ruleText(undefined)).toBe('');
  });
});

describe('matchText', () => {
  it('says nobody, one person or many', () => {
    expect(matchText(0)).toBe('Nobody matches');
    expect(matchText(1)).toBe('1 person matches');
    expect(matchText(23)).toBe('23 people match');
    expect(matchText(12480)).toBe('12,480 people match');
  });
});

describe('audienceText', () => {
  it('says who a broadcast would reach, with the suspended people left out', () => {
    expect(audienceText({ count: 18, with_push: 16 })).toBe('18 people, 16 with a phone notification. Suspended people are left out.');
    expect(audienceText({ count: 1, with_push: 0 })).toBe('1 person, 0 with a phone notification. Suspended people are left out.');
    expect(audienceText({ count: 0, with_push: 0 })).toBe('Nobody. Suspended people are left out.');
  });
});

describe('lastUsedText', () => {
  const now = new Date('2026-12-21T05:00:00Z');
  it('says Never used with no date', () => {
    expect(lastUsedText(null, now)).toBe('Never used');
    expect(lastUsedText('', now)).toBe('Never used');
  });
  it('counts Yangon days', () => {
    expect(lastUsedText('2026-12-21T01:00:00Z', now)).toBe('Used today');
    expect(lastUsedText('2026-12-20T05:00:00Z', now)).toBe('Used yesterday');
    expect(lastUsedText('2026-12-19T05:00:00Z', now)).toBe('Used 2 days ago');
    expect(lastUsedText('2026-12-09T05:00:00Z', now)).toBe('Used 9 Dec');
  });
  it('treats the Yangon midnight edge as the next day', () => {
    // 17:45 UTC on the 20th is 00:15 on the 21st in Yangon.
    expect(lastUsedText('2026-12-20T17:45:00Z', now)).toBe('Used today');
  });
});

describe('scheduledNote', () => {
  it('is empty with none, and singular or plural otherwise', () => {
    expect(scheduledNote(0)).toBe('');
    expect(scheduledNote(undefined)).toBe('');
    expect(scheduledNote(1)).toBe('1 scheduled broadcast uses this group; it keeps the rules it was scheduled with.');
    expect(scheduledNote(3)).toBe('3 scheduled broadcasts use this group; they keep the rules they were scheduled with.');
  });
});

describe('FIELD_DEFS', () => {
  it('offers the spec fields in order with the spec test words', () => {
    expect(FIELD_ORDER).toEqual(['plan', 'plan_ends', 'joined', 'last_active', 'language', 'currency', 'tag', 'family', 'hit_limit', 'entries']);
    const words = Object.fromEntries(FIELD_ORDER.flatMap((f) => FIELD_DEFS[f].ops.map((o) => [o.op, o.label])));
    expect(words).toEqual({
      is: 'is', is_not: 'is not', within_days: 'within', more_than_days: 'more than', never: 'never', has: 'has', has_not: "doesn't have",
      in_one: 'is in one', in_none: 'is in none', this_period: 'this week or month', at_least: 'at least', fewer_than: 'fewer than',
    });
  });
  it('keeps the spec ranges', () => {
    expect(FIELD_DEFS.plan_ends.min).toBe(1);
    expect(FIELD_DEFS.plan_ends.max).toBe(90);
    expect(FIELD_DEFS.joined.max).toBe(3650);
    expect(FIELD_DEFS.entries.min).toBe(0);
    expect(FIELD_DEFS.entries.max).toBe(1000000);
  });
});

describe('ruleHint', () => {
  it('says before for the plan end bound, never on or before', () => {
    const hint = ruleHint({ field: 'plan_ends', op: 'within_days', value: 7 });
    expect(hint).toContain('before');
    expect(hint).not.toMatch(/on or before/i);
    expect(hint).toContain('7');
  });
  it('has no hint for other rules', () => {
    expect(ruleHint({ field: 'plan', op: 'is', value: 'plus' })).toBe('');
  });
});

describe('rules in a draft', () => {
  it('starts with one usable rule', () => {
    expect(draftProblems({ name: 'Plus soon', rules: [blankRule()] })).toEqual([]);
  });

  it('gives a new field its own first test and a sensible value', () => {
    expect(ruleForField('last_active')).toEqual({ field: 'last_active', op: 'within_days', value: 30 });
    expect(ruleForField('family')).toEqual({ field: 'family', op: 'in_one', value: null });
    expect(ruleForField('tag')).toEqual({ field: 'tag', op: 'has', value: '' });
    expect(ruleForField('hit_limit')).toEqual({ field: 'hit_limit', op: 'this_period', value: 'any' });
    expect(ruleForField('language')).toEqual({ field: 'language', op: 'is', value: 'en' });
  });

  it('flags an empty name, 11 rules and a window of 0 days', () => {
    expect(draftProblems({ name: '  ', rules: [blankRule()] })).toEqual(['Give the group a name.']);
    expect(draftProblems({ name: 'x'.repeat(61), rules: [blankRule()] })).toEqual(['The name is 60 characters at most.']);
    expect(draftProblems({ name: 'A', rules: Array.from({ length: 11 }, blankRule) })).toEqual(['A group has at most 10 rules.']);
    expect(draftProblems({ name: 'A', rules: [] })).toEqual(['Add at least one rule.']);
    expect(draftProblems({ name: 'A', rules: [{ field: 'plan_ends', op: 'within_days', value: 0 }] }))
      .toEqual(['Rule 1: enter a whole number from 1 to 90.']);
    expect(draftProblems({ name: 'A', rules: [{ field: 'plan_ends', op: 'within_days', value: 91 }] }))
      .toEqual(['Rule 1: enter a whole number from 1 to 90.']);
    expect(draftProblems({ name: 'A', rules: [{ field: 'joined', op: 'within_days', value: '' }] }))
      .toEqual(['Rule 1: enter a whole number from 1 to 3650.']);
    expect(draftProblems({ name: 'A', rules: [{ field: 'entries', op: 'at_least', value: 1.5 }] }))
      .toEqual(['Rule 1: enter a whole number from 0 to 1,000,000.']);
  });

  it('accepts the ends of each range and zero entries', () => {
    expect(draftProblems({ name: 'A', rules: [{ field: 'plan_ends', op: 'within_days', value: 90 }, { field: 'entries', op: 'fewer_than', value: 0 }] })).toEqual([]);
  });

  it('asks for a tag or currency to be picked', () => {
    expect(draftProblems({ name: 'A', rules: [blankRule(), { field: 'tag', op: 'has', value: '' }] })).toEqual(['Rule 2: pick a tag.']);
    expect(draftProblems({ name: 'A', rules: [{ field: 'currency', op: 'is', value: '' }] })).toEqual(['Rule 1: pick a currency.']);
  });

  it('keeps the name as typed when trimming for the length check', () => {
    expect(draftProblems({ name: ' ' + 'x'.repeat(60) + ' ', rules: [blankRule()] })).toEqual([]);
  });
});

describe('buildRules', () => {
  it('sends numbers as numbers and no value for tests without one', () => {
    expect(buildRules([
      { field: 'plan_ends', op: 'within_days', value: '7' },
      { field: 'last_active', op: 'never', value: 5 },
      { field: 'family', op: 'in_none', value: 'x' },
      { field: 'plan', op: 'is', value: 'plus' },
    ])).toEqual([
      { field: 'plan_ends', op: 'within_days', value: 7 },
      { field: 'last_active', op: 'never', value: null },
      { field: 'family', op: 'in_none', value: null },
      { field: 'plan', op: 'is', value: 'plus' },
    ]);
  });
});

describe('draftFromGroup', () => {
  it('copies the name and rules, or starts blank', () => {
    const group = { name: 'Plus soon', rules: [{ field: 'plan', op: 'is', value: 'plus' }] };
    const draft = draftFromGroup(group);
    expect(draft).toEqual({ name: 'Plus soon', rules: [{ field: 'plan', op: 'is', value: 'plus' }] });
    expect(draft.rules).not.toBe(group.rules);
    expect(draftFromGroup(null).rules).toHaveLength(1);
    expect(draftFromGroup(null).name).toBe('');
  });
});

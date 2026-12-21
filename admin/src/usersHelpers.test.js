import { describe, it, expect } from 'vitest';
import {
  plural, usersCountLine, planEndedNote, activeText, aiCostHeading, utcMonthName, nextMonthFirst,
  daysLeft, planSubtitle, joinedParts, periodLength, languageName, currencyLabel,
} from './usersHelpers';

const label = (p) => ({ free: 'Free', plus: 'Plus', pro: 'Pro' }[p] ?? p);
const NOW = new Date('2026-12-19T06:00:00Z'); // 19 Dec 2026, 12:30 in Yangon

describe('plural', () => {
  it('uses the singular for exactly one', () => {
    expect(plural(1, 'goal')).toBe('1 goal');
    expect(plural(0, 'goal')).toBe('0 goals');
    expect(plural(12, 'goal')).toBe('12 goals');
    expect(plural(1284, 'transaction')).toBe('1,284 transactions');
  });
});

describe('usersCountLine', () => {
  it('reads "of total" only when nothing filters the list', () => {
    const l = usersCountLine({ shown: 10, total: 12480, filtered: false, sort: 'newest' });
    expect(`Showing ${l.shown}${l.rest}`).toBe('Showing 10 of 12,480 people');
    expect(l.sorted).toBe('Sorted by newest joined');
    expect(l.short).toBe('10 of 12,480 · newest first');
  });
  it('leaves the total out when filtered or unknown', () => {
    const f = usersCountLine({ shown: 3, total: 12480, filtered: true, sort: 'last_active' });
    expect(`Showing ${f.shown}${f.rest}`).toBe('Showing 3 people');
    expect(f.short).toBe('3 · last active');
    const u = usersCountLine({ shown: 1, total: null, filtered: false, sort: 'ai_cost' });
    expect(`Showing ${u.shown}${u.rest}`).toBe('Showing 1 person');
    expect(u.sorted).toBe('Sorted by AI cost this month');
  });
  it('handles an empty list', () => {
    const l = usersCountLine({ shown: 0, total: 0, filtered: false, sort: 'oldest' });
    expect(`Showing ${l.shown}${l.rest}`).toBe('Showing 0 of 0 people');
    expect(l.sorted).toBe('Sorted by oldest joined');
  });
});

describe('planEndedNote', () => {
  it('names the plan and the day it ended', () => {
    expect(planEndedNote({ subscription_type: 'plus', effective_plan: 'free', subscription_expires_at: '2026-12-02T10:00:00Z' }, label, NOW)).toBe('Plus ended 2 Dec');
    expect(planEndedNote({ subscription_type: 'pro', effective_plan: 'free', subscription_expires_at: '2026-12-18T10:00:00Z' }, label, NOW)).toBe('Pro ended yesterday');
  });
  it('is empty for people whose plan runs or who were always Free', () => {
    expect(planEndedNote({ subscription_type: 'plus', effective_plan: 'plus' }, label, NOW)).toBe('');
    expect(planEndedNote({ subscription_type: 'free', effective_plan: 'free' }, label, NOW)).toBe('');
  });
  it('still reads without a date', () => {
    expect(planEndedNote({ subscription_type: 'plus', effective_plan: 'free' }, label, NOW)).toBe('Plus ended');
  });
});

describe('activeText', () => {
  it('writes Today and Yesterday in lower case', () => {
    expect(activeText('2026-12-19T01:00:00Z', NOW)).toBe('Active today');
    expect(activeText('2026-12-18T01:00:00Z', NOW)).toBe('Active yesterday');
    expect(activeText('2026-12-16T01:00:00Z', NOW)).toBe('Active 16 Dec');
    expect(activeText(null, NOW)).toBe('');
  });
});

describe('months', () => {
  it('uses the UTC month', () => {
    expect(aiCostHeading(NOW)).toBe('AI cost (Dec, UTC)');
    expect(utcMonthName(NOW)).toBe('December');
    expect(nextMonthFirst(NOW)).toBe('1 January');
    expect(nextMonthFirst(new Date('2026-06-30T23:59:00Z'))).toBe('1 July');
  });
});

describe('long dates and plan subtitle', () => {
  it('counts days left, never below zero', () => {
    expect(daysLeft('2026-12-29T06:00:00Z', NOW)).toBe(10);
    expect(daysLeft('2026-12-01T06:00:00Z', NOW)).toBe(0);
  });
  it('builds the subtitle', () => {
    expect(planSubtitle({ subscription_type: 'pro', effective_plan: 'pro', subscription_expires_at: '2027-03-03T10:00:00Z' }, label, new Date('2026-12-18T10:00:00Z'))).toBe('Pro until 3 March 2027 · 75 days left');
    expect(planSubtitle({ subscription_type: 'pro', effective_plan: 'pro', subscription_expires_at: '2026-12-20T05:00:00Z' }, label, NOW)).toBe('Pro until 20 December 2026 · 1 day left');
    expect(planSubtitle({ subscription_type: 'plus', effective_plan: 'free', subscription_expires_at: '2026-12-02T10:00:00Z' }, label, NOW)).toBe('Plus ended 2 December 2026 · Now on the Free plan');
    expect(planSubtitle({ subscription_type: 'free', effective_plan: 'free' }, label, NOW)).toBe('Free user');
  });
});

describe('joinedParts, periodLength, names', () => {
  it('splits the joined date', () => {
    expect(joinedParts('2026-03-03T10:00:00Z')).toEqual({ value: '3 Mar', note: '2026' });
    expect(joinedParts(null)).toEqual({ value: '—', note: null });
  });
  it('measures a plan period', () => {
    expect(periodLength('2026-12-03T00:00:00Z', '2027-03-03T00:00:00Z')).toBe('3 months');
    expect(periodLength('2026-12-03T00:00:00Z', '2027-12-03T00:00:00Z')).toBe('1 year');
    expect(periodLength('2026-12-03T00:00:00Z', '2026-12-13T00:00:00Z')).toBe('10 days');
    expect(periodLength('2026-12-03T00:00:00Z', '2026-12-04T00:00:00Z')).toBe('1 day');
    expect(periodLength('2026-12-03T00:00:00Z', null)).toBe('No end');
  });
  it('names the language and the currency', () => {
    expect(languageName('my')).toBe('Myanmar');
    expect(languageName('EN')).toBe('English');
    expect(languageName('fr')).toBe('FR');
    expect(currencyLabel({ code: 'mmk', name: 'Myanmar kyat', symbol: 'Ks' })).toBe('Myanmar kyat (Ks)');
    expect(currencyLabel({ code: 'mmk', name: '' })).toBe('MMK');
    expect(currencyLabel({ code: 'thb', name: 'Thai Baht', symbol: '฿', active: false })).toBe('Thai Baht (฿) (switched off)');
    expect(currencyLabel({ code: 'thb', name: '', active: false })).toBe('THB (switched off)');
    expect(currencyLabel({ code: 'thb', name: 'Thai Baht', symbol: '฿', active: true })).toBe('Thai Baht (฿)');
  });
});

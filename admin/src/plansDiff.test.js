import { describe, it, expect } from 'vitest';
import { changesSummary, planPriceLine } from './plansDiff';

const c = (group, label) => ({ group, label, from: 'a', to: 'b' });

describe('changesSummary', () => {
  it('is empty with no changes', () => expect(changesSummary([])).toBe(''));
  it('names plan changes in plain words', () => {
    expect(changesSummary([c('Pro', 'Chat')])).toBe('1 unsaved change: Pro chat');
    expect(changesSummary([c('Pro', 'Chat'), c('Pro', 'Yearly price (MMK)')])).toBe('2 unsaved changes: Pro chat, Pro yearly price');
  });
  it('names contact and owner changes with a colon', () => {
    expect(changesSummary([c('Contact', 'English'), c('Owner', 'Email')])).toBe('2 unsaved changes: Contact: English, Owner: Email');
  });
  it('shows three names then "and N more"', () => {
    const many = [c('Free', 'Chat'), c('Plus', 'Chat'), c('Pro', 'Chat'), c('Pro', 'Reports'), c('Pro', 'AI entries')];
    expect(changesSummary(many)).toBe('5 unsaved changes: Free chat, Plus chat, Pro chat and 2 more');
  });
});

describe('planPriceLine', () => {
  it('says Free for Free', () => expect(planPriceLine('free', '')).toBe('Free'));
  it('formats a monthly price', () => expect(planPriceLine('plus', '5000')).toBe('5,000 Ks a month'));
  it('says when no price is set or it is not a number', () => {
    expect(planPriceLine('pro', '')).toBe('No price set');
    expect(planPriceLine('pro', 'abc')).toBe('No price set');
    expect(planPriceLine('pro', '0')).toBe('No price set');
  });
});

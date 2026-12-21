import { describe, it, expect } from 'vitest';
import { changesSummary, planPriceLine, planChanges } from './plansDiff';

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

describe('planChanges keys', () => {
  const plan = (over) => ({ limits: {}, cost: '1', monthly: '5000', yearly: '', famMembers: '3', famPlaceholders: '1', ...over });
  const draft = (pro) => ({
    plans: { free: plan({ monthly: '', yearly: '' }), plus: plan(), pro },
    contact: { en: '', my: '' },
    owner: { email: '', viber: '', telegram: '', facebook: '', messenger: '' },
  });
  it('gives each per-plan field its server key, and leaves contact edits without one', () => {
    const out = planChanges(draft(plan()), draft(plan({ monthly: '6000', cost: '2' })), []);
    expect(out.find((c) => c.label === 'Monthly price (MMK)').key).toBe('pro.price_monthly_mmk');
    expect(out.find((c) => c.label === 'Monthly cost cap').key).toBe('pro.cost_cap_usd');
    const text = planChanges(draft(plan()), { ...draft(plan()), contact: { en: 'x', my: '' } }, []);
    expect(text[0].key).toBeUndefined();
  });
  it('keys a limit and the family limits', () => {
    const lim = (quota) => ({ chat: { mode: 'counted', quota, period: 'month' } });
    const out = planChanges(draft(plan({ limits: lim('5') })), draft(plan({ limits: lim('6'), famMembers: '4', famPlaceholders: '2' })), ['chat']);
    expect(out.map((c) => c.key).sort()).toEqual(['pro.family_max_members', 'pro.family_max_placeholders', 'pro.limits.chat']);
  });
});

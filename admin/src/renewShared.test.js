import { describe, it, expect } from 'vitest';
import {
  endsLine, hasRenewOffer, renewAmountHint, lastTimeLine, quotedLine, quotedTotal, renewButtonLabel, renewTitle, fillAmountLabel,
} from './renewShared';

describe('renewButtonLabel', () => {
  it('names the plan, the months and the price', () => {
    expect(renewButtonLabel({ plan: 'plus', months: 6, list_price_mmk: 30000 })).toBe('Renew as before: Plus, 6 months, 30,000 Ks');
  });
  it('leaves the kyat out when the price is not given', () => {
    expect(renewButtonLabel({ plan: 'plus', months: 1, list_price_mmk: null })).toBe('Renew as before: Plus, 1 month');
    expect(renewButtonLabel({ plan: 'pro', months: 12 })).toBe('Renew as before: Pro, 12 months');
  });
});

describe('renewAmountHint', () => {
  it('names the list price and the offer months', () => {
    expect(renewAmountHint({ months: 6, list_price_mmk: 30000 })).toBe('Leave empty to record the list price: 30,000 Ks for 6 months');
    expect(renewAmountHint({ months: 1, list_price_mmk: 5000 })).toBe('Leave empty to record the list price: 5,000 Ks for 1 month');
  });
  it('keeps the offer months at 36 (the generic preview named another count)', () => {
    expect(renewAmountHint({ months: 36, list_price_mmk: 90000 })).toBe('Leave empty to record the list price: 90,000 Ks for 36 months');
  });
  it('says today\u2019s list price when the price is not given', () => {
    expect(renewAmountHint({ months: 36, list_price_mmk: null })).toBe("Leave empty to record today's list price for 36 months");
    expect(renewAmountHint({ months: 12 })).toBe("Leave empty to record today's list price for 12 months");
  });
});

describe('hasRenewOffer', () => {
  it('treats missing and null as no offer', () => {
    expect(hasRenewOffer({})).toBe(false);
    expect(hasRenewOffer({ renew_as_before: null })).toBe(false);
    expect(hasRenewOffer({ renew_as_before: { plan: 'plus', months: 1 } })).toBe(true);
  });
});

describe('renewTitle', () => {
  it('uses the first name', () => {
    expect(renewTitle('Nandar Hlaing', 'plus', 6)).toBe("Renew Nandar's Plus for 6 months?");
    expect(renewTitle('Thura', 'pro', 1)).toBe("Renew Thura's Pro for 1 month?");
    expect(renewTitle('Mus', 'pro', 1)).toBe("Renew Mus's Pro for 1 month?");
  });
});

describe('endsLine', () => {
  const now = new Date('2026-12-21T05:00:00Z');
  it('shows today when the plan is not running', () => {
    expect(endsLine({ new_end: '2027-06-20T17:30:00Z', current_end: null }, now)).toBe('Ends 21 Jun 2027 (now 21 Dec 2026)');
  });
  it('shows the current end when there is one', () => {
    expect(endsLine({ new_end: '2027-06-20T17:30:00Z', current_end: '2026-12-31T17:30:00Z' }, now)).toBe('Ends 21 Jun 2027 (now 1 Jan 2027)');
  });
});

describe('lastTimeLine', () => {
  it('shows the last amount paid', () => {
    expect(lastTimeLine({ last_amount_mmk: 27000, last_paid_at: '2026-06-21T04:00:00Z' })).toBe('Last time: 27,000 Ks on 21 Jun 2026');
  });
  it('says nothing without kyat', () => {
    expect(lastTimeLine({ last_amount_mmk: null, last_paid_at: '2026-06-21T04:00:00Z' })).toBe('');
  });
});

describe('quotedLine', () => {
  it('shows the price they asked at when it differs from today', () => {
    expect(quotedLine({ quoted_price_mmk: 7500, price_now_mmk: 9000, billing: 'month' })).toBe('They asked at 7,500 Ks a month (the price in the app then).');
    expect(quotedLine({ quoted_price_mmk: 70000, price_now_mmk: 90000, billing: 'year' })).toBe('They asked at 70,000 Ks a year (the price in the app then).');
  });
  it('is empty when equal or either is missing', () => {
    expect(quotedLine({ quoted_price_mmk: 9000, price_now_mmk: 9000, billing: 'month' })).toBe('');
    expect(quotedLine({ quoted_price_mmk: null, price_now_mmk: 9000, billing: 'month' })).toBe('');
    expect(quotedLine({ quoted_price_mmk: 7500, price_now_mmk: null, billing: 'month' })).toBe('');
    expect(quotedLine({})).toBe('');
  });
});

describe('fillAmountLabel', () => {
  it('names the amount', () => {
    expect(fillAmountLabel(7500)).toBe('Use 7,500 Ks');
  });
});

describe('quotedTotal', () => {
  it('multiplies a monthly price by the months', () => {
    expect(quotedTotal({ quoted_price_mmk: 7500, billing: 'month' }, 6)).toBe(45000);
  });
  it('multiplies a yearly price by whole years only', () => {
    expect(quotedTotal({ quoted_price_mmk: 70000, billing: 'year' }, 24)).toBe(140000);
    expect(quotedTotal({ quoted_price_mmk: 70000, billing: 'year' }, 6)).toBeNull();
  });
  it('is null without a quoted price', () => {
    expect(quotedTotal({ quoted_price_mmk: null, billing: 'month' }, 6)).toBeNull();
  });
});

import { describe, it, expect } from 'vitest';
import {
  PLAN_ROW_LABELS, axisTop, barPercent, barTitle, bookkeepingMonths, changesText, chartSubtitle, defaultBookkeepingMonth, millionsText,
  monthName, monthShort, monthStartText, perPersonUsd, perPlanNote, rateProblem, rateSetText, sumMonths, tickText,
} from './moneyFigures';

const month = (over = {}) => ({
  month: '2026-11', money_in_mmk: 1000, estimated_mmk: 100, ai_cost_usd: 1.1, bills_mmk: 50, bills_usd: 2.2, costs_mmk: 400, profit_mmk: 600, ...over,
});

describe('month names', () => {
  it('names a month', () => {
    expect(monthName('2026-12')).toBe('December');
    expect(monthShort('2026-01')).toBe('Jan');
    expect(monthStartText('2026-12')).toBe('1 Dec 2026');
  });
  it('gives nothing for a bad month', () => {
    expect(monthName('nope')).toBe('');
    expect(monthShort('2026-13')).toBe('');
    expect(monthStartText('x')).toBe('');
  });
});

describe('sumMonths', () => {
  it('adds the figures up', () => {
    const p = sumMonths([month(), month({ ai_cost_usd: 2.2 })]);
    expect(p.money_in_mmk).toBe(2000);
    expect(p.estimated_mmk).toBe(200);
    expect(p.ai_cost_usd).toBe(3.3);
    expect(p.bills_usd).toBe(4.4);
    expect(p.costs_mmk).toBe(800);
    expect(p.profit_mmk).toBe(1200);
  });
  it('has no costs or profit when one month has no rate', () => {
    const p = sumMonths([month(), month({ costs_mmk: null, profit_mmk: null })]);
    expect(p.costs_mmk).toBeNull();
    expect(p.profit_mmk).toBeNull();
    expect(p.money_in_mmk).toBe(2000);
  });
  it('copes with an empty or missing list', () => {
    for (const input of [[], null, undefined]) {
      const p = sumMonths(input);
      expect(p.money_in_mmk).toBe(0);
      expect(p.ai_cost_usd).toBe(0);
      expect(p.costs_mmk).toBe(0);
      expect(p.profit_mmk).toBe(0);
    }
  });
  it('treats a missing number as 0', () => {
    expect(sumMonths([month({ money_in_mmk: undefined })]).money_in_mmk).toBe(0);
  });
});

describe('chart scale', () => {
  it('picks a round top', () => {
    expect(axisTop(7.1e6)).toBe(8);
    expect(axisTop(3.9e6)).toBe(4);
    expect(axisTop(12e6)).toBe(20);
    expect(axisTop(1.2e6)).toBe(2);
    expect(axisTop(0)).toBe(1);
    expect(axisTop(-5)).toBe(1);
    expect(axisTop(NaN)).toBe(1);
  });
  it('writes ticks', () => {
    expect(tickText(8)).toBe('8');
    expect(tickText(0.5)).toBe('0.5');
    expect(tickText(0)).toBe('0');
  });
  it('turns a value into a bar height', () => {
    expect(barPercent(4e6, 8)).toBe(50);
    expect(barPercent(0, 8)).toBe(0);
    expect(barPercent(-3e6, 8)).toBe(0);
    expect(barPercent(20e6, 8)).toBe(100);
    expect(barPercent(1000, 0)).toBe(0);
  });
  it('writes millions, and exact kyat when small', () => {
    expect(millionsText(3.1e6)).toBe('3.1M Ks');
    expect(millionsText(45000)).toBe('45,000 Ks');
    expect(millionsText(-1.5e6)).toBe('-1.5M Ks');
    expect(millionsText(undefined)).toBe('0 Ks');
  });
});

describe('chartSubtitle', () => {
  it('says what is true', () => {
    expect(chartSubtitle([month()], true)).toBe('Millions of kyat. Every month made a profit.');
    expect(chartSubtitle([month(), month({ profit_mmk: -1 })], true)).toBe('Millions of kyat. One month made a loss.');
    expect(chartSubtitle([month({ profit_mmk: -1 }), month({ profit_mmk: -5 })], true)).toBe('Millions of kyat. 2 months made a loss.');
    expect(chartSubtitle([month(), month({ profit_mmk: 0 })], true)).toBe('Millions of kyat. No month made a loss.');
  });
  it('does not claim profit without a rate or for months without one', () => {
    expect(chartSubtitle([month()], false)).toContain('Set a rate');
    expect(chartSubtitle([month({ profit_mmk: null })], true)).toBe('Millions of kyat.');
  });
  it('copes with no months', () => {
    expect(chartSubtitle([], true)).toBe('Millions of kyat.');
    expect(chartSubtitle(undefined, true)).toBe('Millions of kyat.');
  });
});

describe('barTitle', () => {
  it('names money in, costs and profit', () => {
    expect(barTitle(month({ money_in_mmk: 3.1e6, costs_mmk: 1e6, profit_mmk: 2.1e6 }), true, 'Jan 2026'))
      .toBe('Jan 2026: money in 3.1M Ks, costs 1.0M Ks, profit 2.1M Ks');
  });
  it('calls a negative profit a loss', () => {
    expect(barTitle(month({ money_in_mmk: 0, costs_mmk: 1e6, profit_mmk: -1e6 }), true, 'Jan 2026')).toContain('loss 1.0M Ks');
  });
  it('shows money in only without a rate', () => {
    expect(barTitle(month(), false, 'Jan 2026')).toBe('Jan 2026: money in 1,000 Ks');
  });
});

describe('rateProblem', () => {
  it('accepts a normal rate', () => {
    expect(rateProblem('4450')).toBeNull();
    expect(rateProblem(' 4450.1234 ')).toBeNull();
  });
  it('refuses the rest', () => {
    for (const bad of ['', '0', '0.0', '1000000', '12.12345', 'abc', '-5', '.5']) expect(rateProblem(bad)).not.toBeNull();
    expect(rateProblem(undefined)).not.toBeNull();
  });
});

describe('per plan', () => {
  it('shows dollars per person to three decimals under $1', () => {
    expect(perPersonUsd(0.004)).toBe('$0.004');
    expect(perPersonUsd(0.2581)).toBe('$0.258');
    expect(perPersonUsd(null)).toBe('\u2014');
    expect(perPersonUsd(12.5)).toBe('$12.50');
  });
  it('names the plan rows', () => {
    expect(PLAN_ROW_LABELS).toEqual({ free: 'Free', trial: 'Free trial', plus: 'Plus', pro: 'Pro' });
  });
  it('starts the note with what a free person costs', () => {
    const data = { rate: { mmk_per_usd: 4450 }, rows: [{ plan: 'free', people: 10, ai_cost_mmk: 160 }] };
    expect(perPlanNote(data).startsWith('Free people cost about 16 Ks each in AI this month.')).toBe(true);
    expect(perPlanNote(data)).toContain('Bills are shared out by number of people.');
  });
  it('says the month when it is over', () => {
    const data = { month: '2026-11', so_far: false, rate: { mmk_per_usd: 4450 }, rows: [{ plan: 'free', people: 10, ai_cost_mmk: 160 }] };
    expect(perPlanNote(data)).toContain('in November.');
  });
  it('leaves the first sentence out when free people cost nothing', () => {
    const data = { rate: { mmk_per_usd: 4450 }, rows: [{ plan: 'free', people: 10, ai_cost_mmk: 0 }] };
    expect(perPlanNote(data).startsWith('Bills are shared out')).toBe(true);
  });
  it('leaves the first sentence out without a rate or free people', () => {
    expect(perPlanNote({ rate: null, rows: [{ plan: 'free', people: 10, ai_cost_mmk: null }] }).startsWith('Bills are shared out')).toBe(true);
    expect(perPlanNote({ rate: { mmk_per_usd: 1 }, rows: [{ plan: 'free', people: 0, ai_cost_mmk: 0 }] }).startsWith('Bills are shared out')).toBe(true);
  });
});

describe('rate history words', () => {
  it('says who set a rate and when', () => {
    expect(rateSetText({ set_at: '2026-12-01T03:00:00Z', set_by_name: 'Lin Nyi Aung', set_by: 'a@b.com' })).toBe('set 1 Dec by Lin Nyi Aung');
    expect(rateSetText({ set_at: '2026-12-01T03:00:00Z', set_by_name: null, set_by: 'a@b.com' })).toBe('set 1 Dec by a@b.com');
  });
  it('counts changes only when there were several', () => {
    expect(changesText(1)).toBe('');
    expect(changesText(0)).toBe('');
    expect(changesText(undefined)).toBe('');
    expect(changesText(3)).toBe('Changed 3 times');
  });
});

describe('bookkeeping months', () => {
  const now = new Date('2026-12-20T05:00:00Z');
  it('lists 24 months, this month first and marked so far', () => {
    const list = bookkeepingMonths(now);
    expect(list).toHaveLength(24);
    expect(list[0]).toEqual({ value: '2026-12', label: 'December 2026 (so far)' });
    expect(list[1]).toEqual({ value: '2026-11', label: 'November 2026' });
  });
  it('defaults to last month', () => {
    expect(defaultBookkeepingMonth(now)).toBe('2026-11');
    expect(defaultBookkeepingMonth(new Date('2027-01-05T05:00:00Z'))).toBe('2026-12');
  });
  it('uses the Yangon month at the edge', () => {
    // 2026-11-30 18:00 UTC is already 1 Dec in Yangon
    expect(bookkeepingMonths(new Date('2026-11-30T18:00:00Z'))[0].value).toBe('2026-12');
  });
});

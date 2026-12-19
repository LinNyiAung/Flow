import { describe, it, expect } from 'vitest';
import {
  activeSubLine, axisLabels, beforeLastN, chartAriaLabel, chartSubtitle, chartWindow, fmtIsoDay, fmtPct,
  joinedSubLine, lastN, niceMax, paidSubLine, planMix, sumCounts, costPerUserLine, aiCostNote, yangonMonthStartIso,
} from './overviewHelpers';

const series = (counts) => counts.map((count, i) => ({ date: `2026-12-${String(i + 1).padStart(2, '0')}`, count }));

describe('planMix', () => {
  it('gives shares and bar widths that add up to 100', () => {
    const mix = planMix({ free: 11354, plus: 842, pro: 284 });
    expect(mix.map((r) => r.label)).toEqual(['Free', 'Plus', 'Pro']);
    expect(mix.reduce((s, r) => s + r.width, 0)).toBeCloseTo(100, 6);
    expect(fmtPct(mix[0].pct)).toBe('91%');
    expect(fmtPct(mix[1].pct)).toBe('6.7%');
    expect(fmtPct(mix[2].pct)).toBe('2.3%');
  });
  it('handles a total of 0: zero shares, empty bar, no NaN', () => {
    const mix = planMix({ free: 0, plus: 0, pro: 0 });
    for (const r of mix) {
      expect(r.pct).toBe(0);
      expect(r.width).toBe(0);
      expect(fmtPct(r.pct)).toBe('0%');
    }
  });
  it('treats missing or odd values as 0', () => {
    const mix = planMix({ free: undefined, plus: 'x', pro: 5 });
    expect(mix.map((r) => r.count)).toEqual([0, 0, 5]);
    expect(mix[2].pct).toBe(100);
  });
});

describe('fmtPct', () => {
  it('rounds to a whole number from 10 up and keeps one decimal below', () => {
    expect(fmtPct(34.4)).toBe('34%');
    expect(fmtPct(9.96)).toBe('10%');
    expect(fmtPct(2)).toBe('2%');
    expect(fmtPct(0.04)).toBe('0%');
  });
});

describe('KPI sub-lines', () => {
  it('builds the three sub-lines', () => {
    expect(joinedSubLine(318)).toBe('318 joined in the last 30 days');
    expect(activeSubLine(4215, 12480, 1302)).toBe('34% of all users · 1,302 today');
    expect(paidSubLine(842, 284)).toBe('Plus 842 · Pro 284');
  });
  it('drops the share when there are no users', () => {
    expect(activeSubLine(0, 0, 0)).toBe('0 today');
  });
});

describe('AI cost helpers', () => {
  it('gives the cost per active user', () => {
    expect(costPerUserLine(186.4, 4215)).toBe('About $0.044 per active user');
    expect(costPerUserLine('12', 3)).toBe('About $4.000 per active user');
    expect(costPerUserLine(1, 4215)).toBe('About $0.0002 per active user');
  });
  it('leaves the line out with 0 active users or a missing cost', () => {
    expect(costPerUserLine(186.4, 0)).toBeNull();
    expect(costPerUserLine(186.4, undefined)).toBeNull();
    expect(costPerUserLine(undefined, 10)).toBeNull();
    expect(costPerUserLine(null, 10)).toBeNull();
    expect(costPerUserLine('abc', 10)).toBeNull();
  });
  it('finds the start of the month in Yangon time', () => {
    // 20 Dec 2026 noon UTC -> month starts 1 Dec 00:00 Yangon = 30 Nov 17:30 UTC
    expect(yangonMonthStartIso(new Date('2026-12-20T12:00:00Z'))).toBe('2026-11-30T17:30:00.000Z');
    // 31 Dec 18:00 UTC is already 1 Jan 00:30 in Yangon
    expect(yangonMonthStartIso(new Date('2026-12-31T18:00:00Z'))).toBe('2026-12-31T17:30:00.000Z');
  });
});

describe('windows of a series', () => {
  it('takes the last n and the n before', () => {
    const s = series([1, 2, 3, 4, 5, 6]);
    expect(lastN(s, 2).map((p) => p.count)).toEqual([5, 6]);
    expect(beforeLastN(s, 2).map((p) => p.count)).toEqual([3, 4]);
    expect(beforeLastN(s, 4)).toEqual([]);
    expect(lastN(s, 99)).toHaveLength(6);
    expect(lastN(null, 3)).toEqual([]);
    expect(sumCounts(s)).toBe(21);
  });
});

describe('chartWindow', () => {
  const counts = Array.from({ length: 30 }, (_, i) => i + 1);
  const data = { days: 30, signups: series(counts), active: series(counts), signups_total: 465, signups_prev_total: 400, active_total: 300, active_prev_total: 280 };
  it('uses the server totals for 30 days', () => {
    expect(chartWindow(data, 'signups', 30)).toMatchObject({ total: 465, prevTotal: 400, days: 30 });
    expect(chartWindow(data, 'active', 30)).toMatchObject({ total: 300, prevTotal: 280 });
  });
  it('shows the last 7 bars for 7 days and sums them for sign-ups', () => {
    const w = chartWindow(data, 'signups', 7);
    expect(w.items).toHaveLength(7);
    expect(w.total).toBe(24 + 25 + 26 + 27 + 28 + 29 + 30);
    expect(w.prevTotal).toBe(17 + 18 + 19 + 20 + 21 + 22 + 23);
  });
  it('uses the distinct 7-day figure for active people, with no comparison', () => {
    expect(chartWindow(data, 'active', 7, 120)).toMatchObject({ total: 120, prevTotal: null });
    expect(chartWindow(data, 'active', 7).total).toBeNull();
  });
  it('copes with no data', () => {
    expect(chartWindow(null, 'signups', 30)).toEqual({ items: [], total: null, prevTotal: null, days: 30 });
    expect(chartWindow(null, 'signups', 7).items).toEqual([]);
  });
});

describe('chartSubtitle', () => {
  it('says up, down or the same', () => {
    expect(chartSubtitle({ days: 30, total: 318, prevTotal: 271, totalText: 'in total' }))
      .toBe('Last 30 days · 318 in total, up from 271 the 30 days before');
    expect(chartSubtitle({ days: 7, total: 3, prevTotal: 9, totalText: 'in total' }))
      .toBe('Last 7 days · 3 in total, down from 9 the 7 days before');
    expect(chartSubtitle({ days: 30, total: 5, prevTotal: 5, totalText: 'in total' }))
      .toBe('Last 30 days · 5 in total, the same as the 30 days before');
    expect(chartSubtitle({ days: 30, total: 0, prevTotal: 0, totalText: 'in total' }))
      .toBe('Last 30 days · 0 in total, the same as the 30 days before');
  });
  it('leaves out what it does not know', () => {
    expect(chartSubtitle({ days: 7, total: 40, prevTotal: null, totalText: 'different people' })).toBe('Last 7 days · 40 different people');
    expect(chartSubtitle({ days: 30, total: null, prevTotal: null, totalText: 'in total' })).toBe('Last 30 days');
  });
});

describe('niceMax', () => {
  it('gives an even top of at least 4 that holds the biggest bar', () => {
    expect(niceMax(0)).toBe(4);
    expect(niceMax(3)).toBe(4);
    expect(niceMax(5)).toBe(6);
    expect(niceMax(20)).toBe(20);
    expect(niceMax(21)).toBe(24);
    expect(niceMax(99)).toBe(100);
    expect(niceMax(1234)).toBe(1600);
    expect(niceMax(NaN)).toBe(4);
  });
});

describe('axis and aria text', () => {
  it('formats a day without a time zone shift', () => {
    expect(fmtIsoDay('2026-11-19', 2026)).toBe('19 Nov');
    expect(fmtIsoDay('2025-12-31', 2026)).toBe('31 Dec 2025');
    expect(fmtIsoDay('nope', 2026)).toBe('—');
  });
  it('labels start, middle and Today', () => {
    expect(axisLabels(series(Array(30).fill(1)), 2026)).toEqual(['1 Dec', '16 Dec', 'Today']);
    expect(axisLabels(series([1, 2]), 2026)).toEqual(['1 Dec', 'Today']);
    expect(axisLabels(series([1]), 2026)).toEqual(['Today']);
    expect(axisLabels([], 2026)).toEqual([]);
  });
  it('describes the chart, including all zeros and no data', () => {
    expect(chartAriaLabel('Sign-ups per day', series([4, 17, 14]))).toBe('Sign-ups per day for the last 3 days, between 4 and 17 a day, 14 today.');
    expect(chartAriaLabel('Sign-ups per day', series([0, 0]))).toBe('Sign-ups per day for the last 2 days, 0 a day, 0 today.');
    expect(chartAriaLabel('Sign-ups per day', [])).toBe('Sign-ups per day: no data.');
  });
});

describe('aiCostNote', () => {
  const NOW = new Date('2026-12-20T12:00:00Z');
  it('says where the month starts, then the cost per active user', () => {
    expect(aiCostNote(186.4, 4210, NOW)).toBe('Since 1 Dec, Yangon time · About $0.044 per active user');
  });
  it('keeps the start of the month when there is no per-user figure', () => {
    expect(aiCostNote(186.4, 0, NOW)).toBe('Since 1 Dec, Yangon time');
    expect(aiCostNote(undefined, 10, NOW)).toBe('Since 1 Dec, Yangon time');
  });
  it('follows the Yangon month, not the UTC month', () => {
    // 31 Dec 18:00 UTC is already 1 Jan 00:30 in Yangon.
    expect(aiCostNote(1, 10, new Date('2026-12-31T18:00:00Z'))).toMatch(/^Since 1 Jan, Yangon time/);
  });
});

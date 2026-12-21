import { describe, it, expect } from 'vitest';
import {
  STEP_LABELS, stepShare, pctText, changeText, medianText, notFinalText, funnelRows, biggestDrop, shareShade,
  weekLabel, funnelMonths, defaultFunnelMonth, monthName,
} from './growthShared';

const NOW = new Date('2026-12-20T05:00:00Z');

describe('pctText', () => {
  it('shows whole percents, one decimal under 10%, and a dash for nothing', () => {
    expect(pctText(0.7812)).toBe('78%');
    expect(pctText(0.094)).toBe('9.4%');
    expect(pctText(0)).toBe('0%');
    expect(pctText(null)).toBe('—');
    expect(pctText(1)).toBe('100%');
    expect(pctText(0.0996)).toBe('10%');
    expect(pctText(0.0004)).toBe('0%');
    expect(pctText(0.0006)).toBe('0.1%');
  });
});

describe('big counts', () => {
  it('get thousands separators', () => {
    expect(notFinalText({ id: 'active_after_30', count: 1, counted: 100 }, 1320)).toBe('Not final: 1,220 joined less than 30 days ago');
    const rows = funnelRows({ steps: [{ id: 'signed_up', count: 2000, counted: 2000 }, { id: 'verified', count: 700, counted: 2000 }] });
    expect(rows[1].sub).toBe("1,300 haven't verified their email yet");
  });
});

describe('stepShare', () => {
  it('is count over counted, null when nobody was counted', () => {
    expect(stepShare({ count: 3, counted: 4 })).toBe(0.75);
    expect(stepShare({ count: 0, counted: 0 })).toBeNull();
    expect(stepShare(undefined)).toBeNull();
  });
});

describe('changeText', () => {
  it('compares with the month before', () => {
    expect(changeText(0.78, 0.74, 'October')).toBe('Up from 74%');
    expect(changeText(0.7, 0.8, 'October')).toBe('Down from 80%');
    expect(changeText(0.74, 0.74, 'October')).toBe('Same as October');
    expect(changeText(0.7, null, 'October')).toBe('');
    expect(changeText(null, 0.7, 'October')).toBe('');
  });
});

describe('medianText', () => {
  it('says minutes, hours or days, singular for one', () => {
    expect(medianText(12)).toBe('Half of them added it within 12 minutes of signing up');
    expect(medianText(1)).toContain('1 minute ');
    expect(medianText(180)).toContain('3 hours');
    expect(medianText(60)).toContain('1 hour ');
    expect(medianText(2880)).toContain('2 days');
    expect(medianText(null)).toBe('');
  });
});

describe('notFinalText', () => {
  it('counts the people who have not had the time yet', () => {
    expect(notFinalText({ id: 'active_after_30', count: 3, counted: 5 }, 8)).toBe('Not final: 3 joined less than 30 days ago');
    expect(notFinalText({ id: 'active_week1', count: 3, counted: 5 }, 8)).toBe('Not final: 3 joined less than 7 days ago');
    expect(notFinalText({ id: 'verified', count: 4, counted: 6 }, 6)).toBe('');
    expect(notFinalText({ id: 'active_after_30', count: 3, counted: 8 }, 8)).toBe('');
  });
});

const steps = (counts, counted = 6) =>
  ['signed_up', 'verified', 'first_entry', 'budget_or_goal', 'active_week1', 'active_after_30']
    .map((id, i) => ({ id, count: counts[i], counted }));

describe('biggestDrop', () => {
  it('finds the step where the share falls most from the one before', () => {
    const drop = biggestDrop(steps([6, 4, 3, 2, 2, 2]));
    expect(drop.id).toBe('verified');
    expect(drop.text).toBe('never verify');
    expect(drop.label).toBe(STEP_LABELS.verified);
    expect(drop.share).toBeCloseTo(1 / 3, 5);
  });
  it('says "stop here" for the other steps', () => {
    const drop = biggestDrop(steps([6, 6, 6, 1, 1, 1]));
    expect(drop.id).toBe('budget_or_goal');
    expect(drop.text).toBe('stop here');
  });
  it('is null with no sign-ups, and with no fall', () => {
    expect(biggestDrop(steps([0, 0, 0, 0, 0, 0], 0))).toBeNull();
    expect(biggestDrop(steps([6, 6, 6, 6, 6, 6]))).toBeNull();
  });
});

describe('shareShade', () => {
  it('steps at 0.2, 0.4, 0.6 and 0.8', () => {
    expect(shareShade(0.1)).toBe('bg-jade/10');
    expect(shareShade(0.3)).toBe('bg-jade/20');
    expect(shareShade(0.5)).toBe('bg-jade/35');
    expect(shareShade(0.68)).toBe('bg-jade/50');
    expect(shareShade(0.9)).toBe('bg-jade/70');
    expect(shareShade(null)).toBe('');
  });
});

describe('funnelRows', () => {
  const data = {
    month: '2026-11',
    steps: [
      { id: 'signed_up', count: 10, counted: 10 },
      { id: 'verified', count: 7, counted: 10 },
      { id: 'first_entry', count: 5, counted: 10 },
      { id: 'budget_or_goal', count: 2, counted: 10 },
      { id: 'active_week1', count: 1, counted: 10 },
      { id: 'active_after_30', count: 1, counted: 6 },
    ],
    first_entry_median_minutes: 12,
  };
  it('builds a row per step with its label, share and sub line', () => {
    const rows = funnelRows(data);
    expect(rows.map((r) => r.id)).toEqual(data.steps.map((s) => s.id));
    expect(rows[0]).toMatchObject({ label: 'Signed up', count: 10, share: 1, sub: '' });
    expect(rows[1].sub).toBe("3 haven't verified their email yet");
    expect(rows[2].sub).toBe('Half of them added it within 12 minutes of signing up');
    expect(rows[3].sub).toBe('');
    expect(rows[5].sub).toBe('Not final: 4 joined less than 30 days ago');
  });
});

describe('weekLabel and months', () => {
  it('writes a week start as day and month', () => {
    expect(weekLabel('2026-11-16')).toBe('16 Nov');
    expect(weekLabel('2026-12-07')).toBe('7 Dec');
  });
  it('lists this month and the 3 before, newest first, in Yangon time', () => {
    const months = funnelMonths(NOW);
    expect(months.map((m) => m.value)).toEqual(['2026-12', '2026-11', '2026-10', '2026-09']);
    expect(months[0].label).toBe('Dec');
    expect(defaultFunnelMonth(NOW)).toBe('2026-11');
  });
  it('uses the Yangon month near midnight and crosses a year', () => {
    // 31 Dec 18:00 UTC is 1 Jan 00:30 in Yangon.
    expect(funnelMonths(new Date('2026-12-31T18:00:00Z')).map((m) => m.value)).toEqual(['2027-01', '2026-12', '2026-11', '2026-10']);
    expect(defaultFunnelMonth(new Date('2027-01-10T05:00:00Z'))).toBe('2026-12');
  });
  it('names a month', () => {
    expect(monthName('2026-11')).toBe('November');
  });
});

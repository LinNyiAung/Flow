import { describe, expect, it } from 'vitest';
import {
  appendUnique, countAxisTop, endingSubtitle, historyNote, lapsedSubtitle, leftText, paidBeforeText, paidChartMonths, periodText,
  reminderRows, renewalStat, statusBadge, trialRows, trialStatSub,
} from './renewalsShared';

describe('statusBadge', () => {
  it('names each status and gives it a tone', () => {
    expect(statusBadge('asked_upgrade')).toEqual({ label: 'Asked for Pro', tone: 'blue' });
    expect(statusBadge('asked_renew')).toEqual({ label: 'Asked to renew', tone: 'jade' });
    expect(statusBadge('reminded_last')).toEqual({ label: 'Last-day reminder sent', tone: 'gold' });
    expect(statusBadge('reminded')).toEqual({ label: 'Reminder sent', tone: 'gold' });
    expect(statusBadge('none')).toEqual({ label: 'No reminder yet', tone: 'grey' });
  });
  it('treats an unknown status as no reminder', () => {
    expect(statusBadge('whatever').tone).toBe('grey');
  });
});

describe('appendUnique', () => {
  it('skips a person already in the list', () => {
    const out = appendUnique([{ user_id: 'a' }, { user_id: 'b' }], [{ user_id: 'b' }, { user_id: 'c' }]);
    expect(out.map((r) => r.user_id)).toEqual(['a', 'b', 'c']);
    expect(appendUnique(null, [{ user_id: 'x' }])).toHaveLength(1);
  });
});

describe('leftText', () => {
  it('reads days left in plain words', () => {
    expect(leftText(0)).toBe('Today');
    expect(leftText(1)).toBe('1 day');
    expect(leftText(3)).toBe('3 days');
  });
});

describe('paidBeforeText', () => {
  it('counts the months paid', () => {
    expect(paidBeforeText(0)).toBe('No payments recorded');
    expect(paidBeforeText(null)).toBe('No payments recorded');
    expect(paidBeforeText(1)).toBe('Paid 1 month');
    expect(paidBeforeText(6)).toBe('Paid 6 months');
  });
});

describe('endingSubtitle', () => {
  it('adds the kyat line only when the server sent a number', () => {
    expect(endingSubtitle(23, 210000)).toBe('23 paid plans \u00b7 about 210,000 Ks a month if none renew');
    expect(endingSubtitle(1, null)).toBe('1 paid plan');
    expect(endingSubtitle(23, undefined)).toBe('23 paid plans');
  });
});

describe('lapsedSubtitle', () => {
  it('says how many are back on Free', () => {
    expect(lapsedSubtitle(57)).toBe('57 in the last 30 days are back on Free');
    expect(lapsedSubtitle(1)).toBe('1 in the last 30 days is back on Free');
  });
});

describe('renewalStat', () => {
  it('shows the rate and the month', () => {
    expect(renewalStat({ due: 4, renewed: 2, waiting: 0, lapsed: 2, rate: 0.5 }, 'May')).toEqual({
      value: '50%', sub: 'Of plans that ended in May',
    });
  });
  it('mentions plans still in the grace', () => {
    expect(renewalStat({ due: 10, renewed: 5, waiting: 6, lapsed: 2, rate: 0.7143 }, 'November')).toEqual({
      value: '71%', sub: "Of plans that ended in November \u00b7 6 still in the 14 days' grace",
    });
  });
  it('says so when no plans ended', () => {
    expect(renewalStat({ due: 0, renewed: 0, waiting: 0, lapsed: 0, rate: null }, 'May')).toEqual({
      value: '\u2014', sub: 'No plans ended in May',
    });
  });
  it('has no rate while everything is still waiting', () => {
    expect(renewalStat({ due: 3, renewed: 0, waiting: 3, lapsed: 0, rate: null }, 'May').value).toBe('\u2014');
  });
});

describe('trialStatSub', () => {
  it('compares with the 3 months before', () => {
    expect(trialStatSub({ rate: 0.094 }, 0.078)).toBe('Up from 7.8% the 3 months before');
    expect(trialStatSub({ rate: 0.05 }, 0.08)).toBe('Down from 8.0% the 3 months before');
    expect(trialStatSub({ rate: 0.094 }, 0.094)).toBe('Same as the 3 months before');
  });
  it('is empty without both rates', () => {
    expect(trialStatSub({ rate: null }, 0.1)).toBe('');
    expect(trialStatSub({ rate: 0.1 }, null)).toBe('');
  });
});

describe('trialRows', () => {
  const t = { joined: 1024, trial: 688, asked: 141, paid: 96, paid_after_asking: 96, trials_running: 14 };
  it('has the four steps with their small print', () => {
    const rows = trialRows({ ...t, paid_after_asking: 96 }, 30);
    expect(rows.map((r) => r.label)).toEqual(['Joined', 'Claimed the free trial', 'Asked to upgrade', 'Paid for Plus or Pro']);
    expect(rows.map((r) => r.count)).toEqual([1024, 688, 141, 96]);
    expect(rows[0].share).toBe(1);
    expect(rows[1].sub).toBe('Trial is 30 days of Plus');
    expect(rows[2].sub).toBe('Sent an upgrade request from the app');
    expect(rows[3].share).toBeCloseTo(96 / 1024, 5);
    expect(rows[3].sub).toBe('68% of people who asked; 14 trials still running');
  });
  it('leaves out what it cannot say', () => {
    const rows = trialRows({ joined: 0, trial: 0, asked: 0, paid: 0, paid_after_asking: 0, trials_running: 1 }, null);
    expect(rows[0].share).toBeNull();
    expect(rows[1].sub).toBe('');
    expect(rows[3].sub).toBe('1 trial still running');
  });
});

describe('periodText', () => {
  it('writes the Yangon dates short', () => {
    expect(periodText('2026-09-01', '2026-11-30')).toBe('1 Sep \u2013 30 Nov');
  });
});

describe('reminderRows', () => {
  const rem = {
    ends_soon_days: 3,
    rows: [
      { kind: 'none', sent: 23, renewed: 4, lapsed: 19 },
      { kind: 'soon', sent: 412, renewed: 248, lapsed: 164 },
      { kind: 'last', sent: 164, renewed: 41, lapsed: 123 },
    ],
  };
  it('maps the three kinds in order, with the days from the setting', () => {
    const rows = reminderRows(rem);
    expect(rows.map((r) => r.kind)).toEqual(['soon', 'last', 'none']);
    expect(rows.map((r) => r.label)).toEqual(['Ending soon', 'Last day', 'No reminder']);
    expect(rows.map((r) => r.when)).toEqual(['3 days before', '1 day before', '\u2014']);
    expect(rows[0]).toMatchObject({ sent: 412, renewed: 248, rate: '60%' });
    expect(rows[2].rate).toBe('17%');
  });
  it('has no rate when nobody renewed or lapsed, and copes with a missing row', () => {
    const rows = reminderRows({ ends_soon_days: 1, rows: [{ kind: 'soon', sent: 2, renewed: 0, lapsed: 0 }] });
    expect(rows[0].rate).toBe('\u2014');
    expect(rows[0].when).toBe('1 day before');
    expect(rows[1]).toMatchObject({ kind: 'last', sent: 0, renewed: 0 });
  });
});

describe('paidChartMonths', () => {
  it('marks a month without a count as empty', () => {
    const rows = paidChartMonths({ months: [{ month: '2026-11', plus: null, pro: null, so_far: false }, { month: '2026-12', plus: 3, pro: 1, so_far: true }] });
    expect(rows[0]).toMatchObject({ month: '2026-11', label: 'Nov', plus: null, pro: null, empty: true });
    expect(rows[1]).toMatchObject({ label: 'Dec', plus: 3, pro: 1, empty: false });
  });
});

describe('countAxisTop', () => {
  it('gives a round top that is never below 2', () => {
    expect(countAxisTop(0)).toBe(2);
    expect(countAxisTop(3)).toBe(4);
    expect(countAxisTop(9)).toBe(10);
    expect(countAxisTop(1126)).toBe(2000);
  });
});

describe('historyNote', () => {
  it('says when the plan history began', () => {
    expect(historyNote('2026-12-16')).toBe("The plan history began on 16 Dec 2026; earlier months aren't known.");
  });
  it('is empty with no history date or no empty month', () => {
    expect(historyNote(null)).toBe('');
    expect(historyNote('2026-12-16', [{ empty: false }])).toBe('');
    expect(historyNote('2026-12-16', [{ empty: true }])).not.toBe('');
  });
});

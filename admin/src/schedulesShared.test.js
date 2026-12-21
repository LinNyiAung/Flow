import { describe, it, expect } from 'vitest';
import {
  yangonStartIso, lastDayEnd, addDays, maxLastDay, sentenceChanges, scheduleSentence, scheduleProblems, hasPriceChange,
  scheduleRowText, scheduleIntroText, statusText, statusTone, handEditWarning, canManageSchedule, canSchedulePrice, scheduleFieldLabel,
  hasUnschedulable, scheduleErrorText,
} from './schedulesShared';

const NOW = new Date('2027-03-01T00:00:00Z');
const ahead = (ms) => new Date(NOW.getTime() + ms);
const DAY = 86400000;

describe('yangonStartIso and lastDayEnd', () => {
  it('writes a Yangon date and time with its +06:30 offset', () => {
    expect(yangonStartIso('2027-04-01')).toBe('2027-04-01T00:00:00+06:30');
    expect(yangonStartIso('2027-04-01', '18:45')).toBe('2027-04-01T18:45:00+06:30');
  });
  it('ends a last day at 00:00 Yangon the next day', () => {
    expect(lastDayEnd('2027-04-30').toISOString()).toBe('2027-04-30T17:30:00.000Z');
    expect(lastDayEnd('2027-12-31').toISOString()).toBe('2027-12-31T17:30:00.000Z');
  });
  it('adds days to a date text', () => {
    expect(addDays('2027-04-01', 366)).toBe('2028-04-01');
    expect(addDays('2027-04-30', 1)).toBe('2027-05-01');
    expect(maxLastDay('2027-04-01')).toBe('2028-04-01');
  });
});

describe('the sentence', () => {
  const one = [{ label: 'Pro monthly', from: '9,000', to: '7,500 Ks' }];
  it('says what changes and when', () => {
    expect(scheduleSentence(one, '2027-04-01', '2027-04-30')).toBe('Pro monthly 9,000 → 7,500 Ks, from 1 Apr to 30 Apr.');
    expect(scheduleSentence(one, '2027-04-01', '')).toBe('Pro monthly 9,000 → 7,500 Ks, from 1 Apr.');
    expect(scheduleSentence([], '2027-04-01', '')).toBe('');
  });
  it('turns the form changes into words, prices in kyat', () => {
    const out = sentenceChanges([
      { group: 'Pro', label: 'Monthly price (MMK)', from: '9000', to: '7500', key: 'pro.price_monthly_mmk' },
      { group: 'Plus', label: 'Yearly price (MMK)', from: '—', to: '50000', key: 'plus.price_yearly_mmk' },
      { group: 'Pro', label: 'Chat', from: '500 per month', to: '600 per month', key: 'pro.limits.chat' },
      { group: 'Pro', label: 'AI entries', from: 'Locked', to: 'Included', key: 'pro.limits.ai_entries' },
    ]);
    expect(out[0]).toEqual({ label: 'Pro monthly price', from: '9,000', to: '7,500 Ks' });
    expect(out[1]).toEqual({ label: 'Plus yearly price', from: 'no price', to: '50,000 Ks' });
    expect(out[2]).toEqual({ label: 'Pro chat', from: '500 per month', to: '600 per month' });
    expect(out[3].label).toBe('Pro AI entries');
  });
});

describe('scheduleProblems', () => {
  const ok = { start: yangonStartIso('2027-04-01'), lastDay: '2027-04-30', name: 'Thingyan offer' };
  it('is empty for a good schedule', () => expect(scheduleProblems(ok, NOW)).toEqual([]));
  it('flags a start under a minute ahead', () => {
    const p = scheduleProblems({ ...ok, start: ahead(30000).toISOString() }, NOW);
    expect(p).toEqual(['The start must be at least a minute from now']);
  });
  it('flags a start more than 366 days ahead', () => {
    const p = scheduleProblems({ ...ok, start: ahead(367 * DAY).toISOString(), lastDay: '' }, NOW);
    expect(p).toEqual(['The start can be at most 366 days from now']);
  });
  it('flags a last day before the start day, and one more than 366 days after it', () => {
    expect(scheduleProblems({ ...ok, lastDay: '2027-03-31' }, NOW)).toEqual(["The last day can't be before the day it starts"]);
    expect(scheduleProblems({ ...ok, lastDay: '2028-04-02' }, NOW)).toEqual(['The last day can be at most 366 days after the start']);
    expect(scheduleProblems({ ...ok, lastDay: '2028-04-01' }, NOW)).toEqual([]);
    expect(scheduleProblems({ ...ok, lastDay: '2027-04-01' }, NOW)).toEqual([]);
  });
  it('checks the name and a missing start', () => {
    expect(scheduleProblems({ ...ok, name: '   ' }, NOW)).toEqual(["The name can't be empty"]);
    expect(scheduleProblems({ ...ok, name: 'x'.repeat(61) }, NOW)).toEqual(['The name can be at most 60 characters']);
    expect(scheduleProblems({ ...ok, start: '' }, NOW)).toEqual(['Pick the day it starts']);
  });
});

describe('prices need a super admin', () => {
  it('decides by key', () => {
    expect(hasPriceChange([{ key: 'pro.limits.chat' }, { key: 'plus.price_yearly_mmk' }])).toBe(true);
    expect(hasPriceChange([{ key: 'pro.cost_cap_usd' }, { group: 'Contact', label: 'English' }])).toBe(false);
    expect(hasPriceChange([])).toBe(false);
  });
  it('lets only a super admin schedule a price', () => {
    expect(canSchedulePrice('super_admin')).toBe(true);
    expect(canSchedulePrice('admin')).toBe(false);
    expect(canSchedulePrice('moderator')).toBe(false);
  });
  it('shows Cancel and End now by role and price', () => {
    const withPrice = { has_price: true };
    const plain = { has_price: false };
    expect(canManageSchedule(plain, 'admin')).toBe(true);
    expect(canManageSchedule(withPrice, 'admin')).toBe(false);
    expect(canManageSchedule(withPrice, 'super_admin')).toBe(true);
    expect(canManageSchedule(plain, 'moderator')).toBe(false);
    expect(canManageSchedule(withPrice, 'moderator')).toBe(false);
    expect(canManageSchedule(plain, undefined)).toBe(false);
  });
});

describe('what the form can and cannot schedule', () => {
  it('flags an edit that has no per-plan key (a contact text)', () => {
    expect(hasUnschedulable([{ key: 'pro.limits.chat' }, { group: 'Contact', label: 'English' }])).toBe(true);
    expect(hasUnschedulable([{ key: 'pro.limits.chat' }])).toBe(false);
    expect(hasUnschedulable([])).toBe(false);
  });
});

describe('scheduleErrorText', () => {
  const refused = (status, detail, message = 'm') => Object.assign(new Error(message), { status, detail });
  it('names the schedule an overlap clashes with', () => {
    const err = refused(409, { code: 'schedule_overlap', message: 'x', with: 'Thingyan offer' });
    expect(scheduleErrorText(err)).toBe('“Thingyan offer” changes the same setting at the same time. Pick other dates or cancel it first.');
  });
  it('keeps the server sentence for the other refusals', () => {
    expect(scheduleErrorText(refused(422, { code: 'no_changes', message: 'Nothing differs' }))).toBe('Nothing differs');
    expect(scheduleErrorText(refused(409, { code: 'not_scheduled', message: 'x' }))).toBe('That schedule already started or was cancelled.');
    expect(scheduleErrorText(refused(403, { code: 'price_needs_super_admin', message: 'Only a super admin can schedule a price change.' })))
      .toBe('Only a super admin can schedule a price change.');
    expect(scheduleErrorText(refused(422, 'The start must be at least a minute from now', 'The start must be at least a minute from now')))
      .toBe('The start must be at least a minute from now');
  });
});

describe('rows', () => {
  const sched = {
    name: 'Thingyan offer', status: 'scheduled', starts_at: '2027-03-31T17:30:00Z', ends_at: '2027-04-30T17:30:00Z',
    items: [{ key: 'pro.price_monthly_mmk', value: 7500 }], before: null, error: null, has_price: true,
  };
  it('names fields as the Activity log does', () => {
    expect(scheduleFieldLabel('pro.price_monthly_mmk')).toBe('Pro monthly');
    expect(scheduleFieldLabel('plus.cost_cap_usd')).toBe('Plus AI cost cap');
    expect(scheduleFieldLabel('pro.limits.chat_advanced')).toBe('Pro chat advanced');
  });
  it('writes the row line, with the old value once it started', () => {
    expect(scheduleRowText(sched)).toBe('Starts 1 Apr 2027 · Thingyan offer: Pro monthly 7,500 Ks, ends 30 Apr');
    expect(scheduleRowText({ ...sched, before: { 'pro.price_monthly_mmk': 9000 } }))
      .toBe('Starts 1 Apr 2027 · Thingyan offer: Pro monthly 9,000 → 7,500 Ks, ends 30 Apr');
    expect(scheduleRowText({ ...sched, ends_at: null })).toBe('Starts 1 Apr 2027 · Thingyan offer: Pro monthly 7,500 Ks');
  });
  it('writes a limit and a price that is not set', () => {
    const s = { ...sched, ends_at: null, items: [{ key: 'pro.limits.chat', value: { mode: 'counted', quota: 600, period: 'month' } }, { key: 'plus.price_yearly_mmk', value: null }] };
    expect(scheduleRowText(s)).toBe('Starts 1 Apr 2027 · Thingyan offer: Pro chat 600 a month; Plus yearly no price');
  });
});

describe('statusText', () => {
  const base = { starts_at: '2027-04-01T00:00:00+06:30', ends_at: '2027-04-30T17:30:00Z', error: null };
  const early = new Date('2027-03-01T00:00:00Z');
  const late = new Date('2027-04-01T01:00:00Z');
  it('says Scheduled before the start', () => expect(statusText({ ...base, status: 'scheduled' }, early)).toBe('Scheduled'));
  it('says when a start is late, and why when it is waiting', () => {
    expect(statusText({ ...base, status: 'scheduled' }, late)).toBe('Starting soon');
    expect(statusText({ ...base, status: 'scheduled', error: 'Another schedule holds it' }, late)).toBe('Another schedule holds it');
  });
  it('shows the missed reason of a start that waited', () => {
    const e = "Waiting for 'Thingyan' to finish putting its old values back";
    const want = `Missed. ${e}, and its last day passed first, so nothing changed.`;
    expect(statusText({ ...base, status: 'missed', error: e }, late)).toBe(want);
    expect(statusText({ ...base, status: 'missed', error: `${e}.` }, late)).toBe(want);
    expect(statusText({ ...base, status: 'missed', error: null }, late)).toBe("Missed. The server wasn't running between its start and its end, so nothing changed.");
  });
  it('says Running until the last day', () => {
    expect(statusText({ ...base, status: 'running' }, late)).toBe('Running until 30 Apr');
  });
  it('shows the reason on a running row whose end passed and failed', () => {
    const over = new Date('2027-05-01T00:00:00Z');
    const t = statusText({ ...base, status: 'running', error: "Didn't end by itself: the price rules say no. Change the prices by hand." }, over);
    expect(t).toBe("Couldn't put the old values back: the price rules say no. Change the prices by hand. It tries again every minute.");
  });
  it('says End now did not work when the last day has not passed', () => {
    const t = statusText({ ...base, status: 'running', error: "Didn't end by itself: the price rules say no. Change the prices by hand." }, late);
    expect(t).toBe("End now didn't work: the price rules say no. Change the prices by hand. It still ends by itself after 30 Apr, or try End now again.");
    expect(t).not.toMatch(/^Didn't end by itself/);
  });
  it('covers every finished status', () => {
    expect(statusText({ ...base, status: 'done' }, late)).toBe('Started');
    expect(statusText({ ...base, status: 'ended' }, late)).toBe('Ended');
    expect(statusText({ ...base, status: 'cancelled' }, late)).toBe('Cancelled');
    expect(statusText({ ...base, status: 'missed' }, late)).toBe("Missed. The server wasn't running between its start and its end, so nothing changed.");
    expect(statusText({ ...base, status: 'failed', error: "Didn't start: the price rules say no" }, late)).toBe("Didn't start: the price rules say no");
    expect(statusText({ ...base, status: 'failed' }, late)).toBe("Didn't start");
  });
  it('gives each status a tone', () => {
    expect(statusTone({ status: 'running', error: null })).toBe('jade');
    expect(statusTone({ status: 'running', error: 'x' })).toBe('red');
    expect(statusTone({ status: 'failed' })).toBe('red');
    expect(statusTone({ status: 'scheduled' })).toBe('blue');
    expect(statusTone({ status: 'cancelled' })).toBe('grey');
  });
});

describe('scheduleIntroText', () => {
  it('is singular for one change', () => {
    const t = scheduleIntroText(1);
    expect(t).toContain('the change starts');
    expect(t).toContain('the value in force when it starts comes back');
    expect(t).toContain('by hand');
    expect(t).not.toContain('old value');
  });
  it('is plural for many', () => {
    const t = scheduleIntroText(3);
    expect(t).toContain('the 3 changes start');
    expect(t).toContain('the values in force when they start come back');
    expect(t).toContain('except fields someone changes by hand');
  });
});

describe('handEditWarning', () => {
  const running = { name: 'Thingyan offer', status: 'running', ends_at: '2027-04-30T17:30:00Z', items: [{ key: 'pro.price_monthly_mmk', value: 7500 }] };
  it('names the running schedule for a changed key', () => {
    expect(handEditWarning([{ key: 'pro.price_monthly_mmk' }], [running]))
      .toBe('Pro monthly is part of “Thingyan offer” (until 30 Apr). If you save, it won\'t go back by itself.');
  });
  it('is empty for other fields, for schedules not running, and for edits without a key', () => {
    expect(handEditWarning([{ key: 'pro.limits.chat' }], [running])).toBe('');
    expect(handEditWarning([{ key: 'pro.price_monthly_mmk' }], [{ ...running, status: 'scheduled' }])).toBe('');
    expect(handEditWarning([{ group: 'Contact', label: 'English' }], [running])).toBe('');
    expect(handEditWarning([], [running])).toBe('');
    expect(handEditWarning([{ key: 'pro.price_monthly_mmk' }], [])).toBe('');
  });
  it('says "are" for several fields and covers a schedule with no end', () => {
    const two = { ...running, ends_at: null, items: [...running.items, { key: 'pro.price_yearly_mmk', value: 70000 }] };
    expect(handEditWarning([{ key: 'pro.price_monthly_mmk' }, { key: 'pro.price_yearly_mmk' }], [two]))
      .toBe('Pro monthly and Pro yearly are part of “Thingyan offer”. If you save, they won\'t go back by themselves.');
  });
});

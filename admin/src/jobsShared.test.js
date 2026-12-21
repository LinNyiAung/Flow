import { describe, it, expect } from 'vitest';
import {
  statusTone, statusText, durationText, nextRunText, healthyCount, problemBanner, dayText, failedTimesText,
  notRunnableReason, triggerText, clockText, finishText,
} from './jobsShared';

describe('statusTone and statusText', () => {
  it('colour and word each status', () => {
    expect(statusTone('ok')).toBe('jade');
    expect(statusTone('problem')).toBe('gold');
    expect(statusTone('skipped')).toBe('gold');
    expect(statusTone('missed')).toBe('gold');
    expect(statusTone('interrupted')).toBe('gold');
    expect(statusTone('failed')).toBe('red');
    expect(statusTone('running')).toBe('blue');
    expect(statusTone('whatever')).toBe('grey');
    expect(statusText('ok')).toBe('Done');
    expect(statusText('problem')).toBe('Some failed');
    expect(statusText('failed')).toBe('Failed');
    expect(statusText('interrupted')).toBe('Interrupted');
    expect(statusText(null)).toBe('\u2014');
  });
});

describe('durationText', () => {
  it('reads as the design does', () => {
    expect(durationText(100)).toBe('0.1 s');
    expect(durationText(41000)).toBe('41 s');
    expect(durationText(125000)).toBe('2 min 5 s');
    expect(durationText(120000)).toBe('2 min');
    expect(durationText(null)).toBe('\u2014');
    expect(durationText(undefined)).toBe('\u2014');
  });
});

describe('nextRunText', () => {
  // 11:43 AM Yangon (UTC+6:30) = 05:13 UTC.
  const now = new Date('2026-12-20T05:00:00Z');
  it('shows only the time for today', () => {
    expect(nextRunText('2026-12-20T05:13:00Z', now)).toBe('11:43 AM');
  });
  it('says Tomorrow for the next Yangon day', () => {
    // 03:15 AM Yangon on the 21st = 20:45 UTC on the 20th.
    expect(nextRunText('2026-12-20T20:45:00Z', now)).toBe('Tomorrow, 3:15 AM');
  });
  it('gives the date for a later day', () => {
    expect(nextRunText('2026-12-22T20:45:00Z', now)).toBe('23 Dec, 3:15 AM');
  });
  it('has a dash without a time', () => {
    expect(nextRunText(null, now)).toBe('\u2014');
    expect(nextRunText('nonsense', now)).toBe('\u2014');
  });
});

describe('healthyCount', () => {
  it('counts last runs that are ok or running', () => {
    expect(healthyCount([{ last_run: { status: 'ok' } }, { last_run: { status: 'failed' } }, { last_run: null }])).toEqual({ ok: 1, total: 3 });
    expect(healthyCount([{ last_run: { status: 'running' } }])).toEqual({ ok: 1, total: 1 });
    expect(healthyCount(undefined)).toEqual({ ok: 0, total: 0 });
  });
});

describe('problemBanner', () => {
  const jobs = [
    { id: 'a', name: 'A', failing: true, failed_24h: 1, last_run: { status: 'failed', error: 'Boom', summary: null } },
    { id: 'b', name: 'B', failing: true, failed_24h: 3, last_run: { status: 'problem', error: null, summary: 'Sent 1, missed 2' } },
    { id: 'c', name: 'C', failing: false, failed_24h: 0, last_run: { status: 'ok' } },
  ];
  it('picks the failing job with the most failures', () => {
    const banner = problemBanner(jobs);
    expect(banner.job.id).toBe('b');
    expect(banner.failed).toBe(3);
    expect(banner.error).toBe('Sent 1, missed 2');
  });
  it('uses the last run error when there is one', () => {
    expect(problemBanner([jobs[0]]).error).toBe('Boom');
  });
  it('leaves out a job that failed earlier but is not failing now (the alert rule calls it fine)', () => {
    const past = { id: 'd', name: 'D', failing: false, failed_24h: 5, last_run: { status: 'ok' } };
    expect(problemBanner([past])).toBeNull();
    expect(problemBanner([past, jobs[0]]).job.id).toBe('a');
    expect(problemBanner([{ ...jobs[1], failing: undefined }])).toBeNull();
  });
  it('is null when nothing failed', () => {
    expect(problemBanner([jobs[2]])).toBeNull();
    expect(problemBanner([])).toBeNull();
    expect(problemBanner(undefined)).toBeNull();
  });
});

describe('dayText', () => {
  it('words the day of a local job', () => {
    expect(dayText({ day: '1st' })).toBe('1st only');
    expect(dayText({ day: 'Monday' })).toBe('Mondays');
    expect(dayText({ day: null })).toBe('Every day');
  });
});

describe('small texts', () => {
  it('words the failure count', () => {
    expect(failedTimesText(1)).toBe('failed once in 24 h');
    expect(failedTimesText(3)).toBe('failed 3 times in 24 h');
  });
  it('gives a reason only for a job without Run now', () => {
    expect(notRunnableReason({ id: 'x', run_now: true })).toBeNull();
    expect(notRunnableReason({ id: 'purge_held_accounts', run_now: false })).toMatch(/for good/);
    expect(notRunnableReason({ id: 'local_insights_tick', run_now: false })).toMatch(/paid AI/);
    expect(notRunnableReason({ id: 'other', run_now: false })).toBe('Runs on its own');
  });
  it('tells how a Run now ended in plain sentences', () => {
    expect(finishText('Plan expiry', { status: 'ok', summary: '2 moved to Free' })).toEqual({ kind: 'success', text: 'Plan expiry finished: 2 moved to Free' });
    expect(finishText('Plan expiry', { status: 'failed', error: 'Boom' })).toEqual({ kind: 'error', text: 'Plan expiry failed: Boom' });
    expect(finishText('Due broadcasts', { status: 'problem', summary: 'Sent 1, missed 2' }).text).toBe('Due broadcasts finished, but some of it failed: Sent 1, missed 2');
    expect(finishText('Due broadcasts', { status: 'problem' }).text).toBe('Due broadcasts finished, but some of it failed');
    expect(finishText('X', { status: 'skipped' }).text).toBe('X was skipped because it was still running from before');
    expect(finishText('X', { status: 'missed' }).text).toBe('X could not start on time and was missed');
    expect(finishText('X', { status: 'interrupted' }).text).toBe('X was cut short by a server restart');
    expect(finishText('X', { status: 'ok' }).text).toBe('X finished: done');
  });
  it('shows a local job time on the 12-hour clock', () => {
    expect(clockText('09:00')).toBe('9:00 AM');
    expect(clockText('00:15')).toBe('12:15 AM');
    expect(clockText('12:00')).toBe('12:00 PM');
    expect(clockText('18:30')).toBe('6:30 PM');
    expect(clockText(null)).toBe('\u2014');
  });
  it('says how a run started', () => {
    expect(triggerText({ trigger: 'manual' })).toBe('Run now');
    expect(triggerText({ trigger: 'schedule' })).toBe('On schedule');
  });
});

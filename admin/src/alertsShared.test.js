import { describe, it, expect } from 'vitest';
import {
  summaryTimes, timeLabel, timeChoices, alertDraft, alertPatch, alertChanges, alertChangeCount, addsMoneyIn,
  recipientsText, testResultText, testResultTone, eventState, eventLine, telegramInfo,
} from './alertsShared';

const server = () => ({
  rules: [
    { id: 'job_failed', title: 'A background job failed', on: true, telegram: true, email: true, email_allowed: true },
    { id: 'email_failing', title: 'Emails are failing', on: true, telegram: true, email: false, email_allowed: false },
  ],
  summary: { on: true, time: '08:30', telegram: true, email: true, include: ['new_people', 'ai_cost'] },
});

describe('summaryTimes and timeLabel', () => {
  it('lists 96 quarter-hours', () => {
    const t = summaryTimes();
    expect(t).toHaveLength(96);
    expect(t[0]).toBe('00:00');
    expect(t[1]).toBe('00:15');
    expect(t[95]).toBe('23:45');
  });

  it('writes a 12-hour label', () => {
    expect(timeLabel('08:30')).toBe('8:30 AM');
    expect(timeLabel('13:00')).toBe('1:00 PM');
    expect(timeLabel('00:15')).toBe('12:15 AM');
    expect(timeLabel('12:00')).toBe('12:00 PM');
  });

  it('adds a stored time that is not a quarter-hour', () => {
    expect(timeChoices('08:30')).toHaveLength(96);
    expect(timeChoices('08:10')).toHaveLength(97);
    expect(timeChoices('08:10')).toContain('08:10');
  });
});

describe('alertDraft, alertPatch and alertChanges', () => {
  it('has no changes for an untouched draft', () => {
    const s = server();
    expect(alertChanges(s, alertDraft(s))).toBe(false);
    expect(alertPatch(s, alertDraft(s))).toEqual({});
    expect(alertChangeCount(s, alertDraft(s))).toBe(0);
  });

  it('sees a rule switch flip and names only that switch', () => {
    const s = server();
    const d = alertDraft(s);
    d.rules[0].on = false;
    expect(alertChanges(s, d)).toBe(true);
    expect(alertPatch(s, d)).toEqual({ rules: [{ id: 'job_failed', on: false }] });
    expect(alertChangeCount(s, d)).toBe(1);
  });

  it('names only the summary fields that changed', () => {
    const s = server();
    const d = alertDraft(s);
    d.summary.time = '09:15';
    d.summary.telegram = false;
    expect(alertPatch(s, d)).toEqual({ summary: { telegram: false, time: '09:15' } });
    expect(alertChangeCount(s, d)).toBe(2);
  });

  it('compares the include list without caring about order', () => {
    const s = server();
    const d = alertDraft(s);
    d.summary.include = ['ai_cost', 'new_people'];
    expect(alertChanges(s, d)).toBe(false);
    d.summary.include = ['ai_cost', 'new_people', 'money_in'];
    expect(alertPatch(s, d)).toEqual({ summary: { include: ['ai_cost', 'new_people', 'money_in'] } });
  });

  it('does not change the server answer it copies from', () => {
    const s = server();
    const d = alertDraft(s);
    d.summary.include.push('x');
    expect(s.summary.include).toEqual(['new_people', 'ai_cost']);
  });

  it('knows when Money in is being turned on', () => {
    const s = server();
    const d = alertDraft(s);
    d.summary.include.push('money_in');
    expect(addsMoneyIn(s, alertPatch(s, d))).toBe(true);
    const d2 = alertDraft(s);
    d2.summary.include = ['new_people'];
    expect(addsMoneyIn(s, alertPatch(s, d2))).toBe(false);
    expect(addsMoneyIn(s, {})).toBe(false);
  });
});

describe('recipientsText', () => {
  const me = 'me@x.com';
  it('says who gets the email', () => {
    expect(recipientsText([], me)).toBe('Nobody yet');
    expect(recipientsText(undefined, me)).toBe('Nobody yet');
    expect(recipientsText([{ email: 'me@x.com' }], me)).toBe('You');
    expect(recipientsText([{ email: 'ME@x.com' }], me)).toBe('You');
    expect(recipientsText([{ email: 'me@x.com' }, { name: 'Su Myat', email: 's@x.com' }], me)).toBe('You and Su Myat');
    expect(recipientsText([{ email: 'me@x.com' }, { name: 'A', email: 'a@x.com' }, { name: 'B', email: 'b@x.com' }], me)).toBe('You and 2 others');
  });

  it('works when the caller is not on the list', () => {
    expect(recipientsText([{ name: 'Su Myat', email: 's@x.com' }], me)).toBe('Su Myat');
    expect(recipientsText([{ email: 'a@x.com' }, { email: 'b@x.com' }], me)).toBe('2 people');
    expect(recipientsText([{ email: 'a@x.com' }], me)).toBe('a@x.com');
  });
});

describe('testResultText and testResultTone', () => {
  it('describes each mix of channels', () => {
    expect(testResultText({ telegram: 'sent', email: { sent: 1, failed: 0 } })).toBe('Sent to Telegram and 1 email.');
    expect(testResultText({ telegram: 'sent', email: { sent: 2, failed: 0 } })).toBe('Sent to Telegram and 2 emails.');
    expect(testResultText({ telegram: 'off', email: { sent: 1, failed: 0 } })).toBe('Telegram is off. Sent to 1 email.');
    expect(testResultText({ telegram: 'sent', email: null })).toBe('Sent to Telegram. Nobody gets email alerts yet.');
    expect(testResultText({ telegram: 'off', email: null })).toBe('Telegram is off. Nobody gets email alerts yet.');
  });

  it("shows the server's Telegram failure text as it came", () => {
    expect(testResultText({ telegram: 'failed', telegram_error: 'HTTP 401', email: null }))
      .toBe('Telegram failed (HTTP 401). Nobody gets email alerts yet.');
    expect(testResultText({ telegram: 'failed', telegram_error: 'HTTPError (401)', email: { sent: 1, failed: 0 } }))
      .toBe('Telegram failed (HTTPError (401)). Sent to 1 email.');
    expect(testResultText({ telegram: 'failed', telegram_error: null, email: null }))
      .toBe('Telegram failed. Nobody gets email alerts yet.');
  });

  it('mentions emails that failed', () => {
    expect(testResultText({ telegram: 'sent', email: { sent: 1, failed: 1 } })).toBe('Sent to Telegram and 1 email. 1 email could not be sent.');
    expect(testResultText({ telegram: 'off', email: { sent: 0, failed: 2 } })).toBe('Telegram is off. 2 emails could not be sent.');
  });

  it('picks a tone', () => {
    expect(testResultTone({ telegram: 'sent', email: null })).toBe('ok');
    expect(testResultTone({ telegram: 'off', email: { sent: 1, failed: 0 } })).toBe('ok');
    expect(testResultTone({ telegram: 'off', email: null })).toBe('warn');
    expect(testResultTone({ telegram: 'failed', email: null })).toBe('bad');
    expect(testResultTone({ telegram: 'sent', email: { sent: 1, failed: 1 } })).toBe('bad');
  });
});

describe('eventState and eventLine', () => {
  const now = new Date('2026-12-20T09:00:00Z'); // 3:30 PM in Yangon
  it('tells open, fixed and one-off rows apart', () => {
    expect(eventState({ resolved_at: null, once: false })).toBe('open');
    expect(eventState({ resolved_at: '2026-12-20T05:40:00Z', once: false })).toBe('fixed');
    expect(eventState({ resolved_at: '2026-12-20T05:40:00Z', once: true })).toBe('sent');
  });

  it('writes the line with the Yangon clock', () => {
    const open = { title: 'A background job failed', label: 'Downgrade expired Plus and Pro plans', opened_at: '2026-12-20T05:12:00Z', resolved_at: null };
    expect(eventLine(open, now)).toBe('A background job failed \u00b7 Downgrade expired Plus and Pro plans \u00b7 since 11:42 AM');
    const fixed = { ...open, resolved_at: '2026-12-20T05:40:00Z' };
    expect(eventLine(fixed, now)).toBe('A background job failed \u00b7 Downgrade expired Plus and Pro plans \u00b7 fixed 12:10 PM');
    const once = { title: 'Unusual AI cost', label: 'AI cost today', once: true, opened_at: '2026-12-20T05:12:00Z', resolved_at: '2026-12-20T05:12:00Z' };
    expect(eventLine(once, now)).toBe('Unusual AI cost \u00b7 AI cost today \u00b7 sent 11:42 AM');
  });

  it('adds the day for an earlier day and falls back to the rule id', () => {
    const old = { rule: 'disk_low', label: 'Server disk', opened_at: '2026-12-19T05:12:00Z', resolved_at: null };
    expect(eventLine(old, now)).toBe('disk_low \u00b7 Server disk \u00b7 since Yesterday, 11:42 AM');
  });
});

describe('telegramInfo', () => {
  it('says plainly that Telegram is set on the server when it is off', () => {
    const info = telegramInfo({ configured: false, chat: null });
    expect(info.on).toBe(false);
    expect(info.text).toMatch(/Telegram is off/);
    expect(info.text).toMatch(/server/);
    expect(telegramInfo(null).on).toBe(false);
  });

  it('shows the masked chat when it is on', () => {
    const info = telegramInfo({ configured: true, chat: '\u2022\u2022\u2022\u2022242', last_error: null, last_sent_at: null });
    expect(info.on).toBe(true);
    expect(info.text).toBe('On. Messages go to the chat set on the server (\u2022\u2022\u2022\u2022242).');
    expect(info.problem).toBeNull();
  });

  it("reports a failure after the last good send, in the server's words", () => {
    const failed = telegramInfo({ configured: true, chat: 'x', last_sent_at: '2026-12-20T01:00:00Z', last_error: { at: '2026-12-20T02:00:00Z', error: 'HTTPError (401)' } });
    expect(failed.problem).toBe('The last Telegram message could not be sent (HTTPError (401)).');
    const healed = telegramInfo({ configured: true, chat: 'x', last_sent_at: '2026-12-20T03:00:00Z', last_error: { at: '2026-12-20T02:00:00Z', error: 'HTTPError (401)' } });
    expect(healed.problem).toBeNull();
  });
});

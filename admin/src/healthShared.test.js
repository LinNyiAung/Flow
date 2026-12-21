import { describe, it, expect } from 'vitest';
import {
  bytesText, uptimeText, diskTone, memoryTone, databaseTone, toneLabel, toneBadge, migrationText, mailServerText,
  mailCountsText, usingGmailValues, passwordText, thingsRows,
} from './healthShared';

describe('bytesText', () => {
  it('uses the biggest fitting unit', () => {
    expect(bytesText(2.1 * 1024 ** 3)).toBe('2.1 GB');
    expect(bytesText(2 * 1024 ** 3)).toBe('2 GB');
    expect(bytesText(38 * 1024 ** 2)).toBe('38 MB');
    expect(bytesText(512 * 1024)).toBe('512 KB');
    expect(bytesText(null)).toBe('\u2014');
  });
});

describe('uptimeText', () => {
  it('words days, hours and minutes', () => {
    expect(uptimeText(12 * 86400 + 5)).toBe('Up 12 days');
    expect(uptimeText(86400)).toBe('Up 1 day');
    expect(uptimeText(3 * 3600)).toBe('Up 3 h');
    expect(uptimeText(5 * 60 + 2)).toBe('Up 5 min');
    expect(uptimeText(null)).toBe('\u2014');
  });
});

describe('tones', () => {
  it('disk: watch from 80, problem from 90', () => {
    expect(diskTone(79.9)).toBe('fine');
    expect(diskTone(80)).toBe('watch');
    expect(diskTone(90)).toBe('problem');
    expect(diskTone(null)).toBeNull();
  });
  it('memory: watch under 15%, problem under 5%, unknown stays unknown', () => {
    expect(memoryTone(0.04, 1)).toBe('problem');
    expect(memoryTone(0.1, 1)).toBe('watch');
    expect(memoryTone(0.5, 1)).toBe('fine');
    expect(memoryTone(null, 1)).toBeNull();
    expect(memoryTone(1, 0)).toBeNull();
  });
  it('database: a version mismatch is a problem, a slow answer a watch', () => {
    expect(databaseTone({ migration_ok: true, ping_ms: 5 })).toBe('fine');
    expect(databaseTone({ migration_ok: false, migration_code: 'b2', migration_db: 'a1', ping_ms: 5 })).toBe('problem');
    expect(databaseTone({ migration_ok: false, migration_code: null, migration_db: 'a1', ping_ms: 5 })).toBeNull();
    expect(databaseTone({ migration_ok: false, migration_code: 'b2', migration_db: null, ping_ms: 5 })).toBeNull();
    expect(databaseTone({ migration_ok: true, ping_ms: 1500 })).toBe('watch');
    expect(databaseTone({ error: 'unavailable' })).toBeNull();
  });
  it('labels and badge tones, with null as not known', () => {
    expect(toneLabel('fine')).toBe('Fine');
    expect(toneLabel('watch')).toBe('Watch');
    expect(toneLabel('problem')).toBe('Problem');
    expect(toneLabel(null)).toBe('Not known');
    expect(toneBadge('fine')).toBe('jade');
    expect(toneBadge('watch')).toBe('gold');
    expect(toneBadge('problem')).toBe('red');
    expect(toneBadge(null)).toBe('grey');
  });
});

describe('migrationText', () => {
  it('says up to date, behind, or not known', () => {
    expect(migrationText({ migration_ok: true })).toBe('Up to date');
    expect(migrationText({ migration_ok: false, migration_code: 'b2', migration_db: 'a1' }))
      .toBe('Behind: the code expects b2, the database is at a1');
    expect(migrationText({ migration_ok: false, migration_code: null, migration_db: 'a1' })).toBe('Not known');
  });
});

describe('mail texts', () => {
  it('writes the server line', () => {
    expect(mailServerText({ host: 'smtp.gmail.com', port: 587, security: 'starttls' })).toBe('smtp.gmail.com:587 \u00b7 STARTTLS');
    expect(mailServerText({ host: 'mail.example.com', port: 465, security: 'ssl' })).toBe('mail.example.com:465 \u00b7 SSL');
  });
  it('writes the counters', () => {
    expect(mailCountsText({ sent: 214, failed: 0 })).toBe('214 sent, 0 failed since the server started');
    expect(mailCountsText(null)).toBe('0 sent, 0 failed since the server started');
  });
  it('knows when every value is the Gmail fallback', () => {
    const all = { host: true, port: true, security: true, username: true, password: true, from: true };
    expect(usingGmailValues({ using_fallback: all })).toBe(true);
    expect(usingGmailValues({ using_fallback: { ...all, host: false } })).toBe(false);
    expect(usingGmailValues({})).toBe(false);
  });
  it('says whether a password is set', () => {
    expect(passwordText({ password_set: true })).toBe('Set on the server');
    expect(passwordText({ password_set: false })).toBe('Not set');
  });
});

describe('thingsRows', () => {
  const health = {
    things: { jobs_failed_24h: 2, broadcasts_missed_24h: 1, broadcasts_failed_24h: 0, reports_stuck: 0 },
    email: { stats: { sent: 214, failed: 0 } },
    ai: { providers: [{ label: 'Gemini', configured: true, state: 'cooling' }, { label: 'Claude', configured: false, state: 'unused' }], cost_cap_hits_today: 3 },
  };
  it('builds a row per thing, with links where a page exists', () => {
    const rows = thingsRows(health);
    expect(rows.map((r) => r.key)).toEqual(['jobs', 'broadcasts', 'reports', 'email', 'ai', 'cap']);
    expect(rows[0]).toMatchObject({ tab: 'jobs', tone: 'watch', text: '2 runs failed in 24 h' });   // no scheduler part here
    expect(rows[1]).toMatchObject({ tab: 'broadcast', tone: 'watch', text: '1 missed, 0 failed in 24 h' });
    expect(rows[2]).toMatchObject({ tone: 'fine', text: 'None stuck' });
    expect(rows[4]).toMatchObject({ tab: 'ai', tone: 'watch' });
    expect(rows[4].text).toContain('Gemini');
    expect(rows[4].text).not.toContain('Claude');
    expect(rows[5].text).toBe('3 people stopped by their cost cap today');
  });
  it('makes the jobs row red only for a job failing by the alert rule, and counts a past failure plainly', () => {
    const one = { ...health, things: { ...health.things, jobs_failed_24h: 1 } };
    expect(thingsRows({ ...one, scheduler: { running: true, jobs_failing: 0 } })[0])
      .toMatchObject({ tone: 'fine', text: '1 run failed in 24 h, none failing now' });
    expect(thingsRows({ ...one, scheduler: { running: true, jobs_failing: 1 } })[0])
      .toMatchObject({ tone: 'problem', text: '1 job is failing now \u00b7 1 run failed in 24 h' });
    expect(thingsRows({ ...health, scheduler: { running: true, jobs_failing: 2 } })[0].text).toBe('2 jobs are failing now \u00b7 2 runs failed in 24 h');
    expect(thingsRows({ ...one, scheduler: { error: 'unavailable' } })[0]).toMatchObject({ tone: 'watch' });
    const none = { ...health, things: { ...health.things, jobs_failed_24h: 0 }, scheduler: { jobs_failing: 0 } };
    expect(thingsRows(none)[0]).toMatchObject({ tone: 'fine', text: 'Nothing failed in 24 h' });
  });
  it('says so for a part the server could not read', () => {
    const rows = thingsRows({ things: { error: 'unavailable' }, email: { error: 'unavailable' }, ai: { error: 'unavailable' } });
    expect(rows.every((r) => r.tone === null)).toBe(true);
    expect(rows.map((r) => r.key)).toEqual(['things', 'email', 'ai']);
  });
});

import { describe, it, expect } from 'vitest';
import { actionName, actionTone, actorText, groupByDay, isSystemActor } from './activityShared';

// 18 Dec 2026, 12:00 in Yangon (UTC+6:30) is 05:30 UTC.
const NOW = new Date('2026-12-18T05:30:00Z');

describe('actionName', () => {
  it('uses the log names', () => {
    expect(actionName('plans_update')).toBe('Plans changed');
    expect(actionName('user_suspended')).toBe('User suspended');
  });
  it('names the people actions of Step 2 round A', () => {
    const codes = [
      'tag_created', 'tag_deleted', 'tag_updated', 'user_insight_regenerated', 'user_note_added', 'user_note_deleted',
      'user_note_edited', 'user_plan_refresh_sent', 'user_reset_codes_unlocked', 'user_stuck_report_released',
      'user_tag_added', 'user_tag_removed', 'user_tags_changed', 'user_trial_extended', 'users_exported',
    ];
    for (const code of codes) {
      const name = actionName(code);
      expect(name).not.toBe('');
      expect(name).not.toContain('_');
    }
    expect(actionName('users_exported')).toBe('People list downloaded');
  });
  it('keeps old delete rows as plain deletes and names the hold on its own', () => {
    expect(actionName('deleted_user')).toBe('User deleted');
    expect(actionName('user_held')).toBe('User deleted (held 30 days)');
  });
  it('falls back to plain words', () => {
    expect(actionName('something_new_happened')).toBe('Something new happened');
    expect(actionName('')).toBe('');
    expect(actionName(null)).toBe('');
  });
});

describe('groupByDay', () => {
  it('groups runs of one day and keeps the order', () => {
    const rows = [
      { id: 1, timestamp: '2026-12-18T05:00:00Z' },
      { id: 2, timestamp: '2026-12-18T01:00:00Z' },
      { id: 3, timestamp: '2026-12-17T05:00:00Z' },
    ];
    const g = groupByDay(rows, NOW);
    expect(g.map((x) => x.heading)).toEqual(['Today, 18 December', 'Yesterday, 17 December']);
    expect(g[0].rows.map((r) => r.id)).toEqual([1, 2]);
  });
  it('copes with nothing', () => {
    expect(groupByDay([], NOW)).toEqual([]);
    expect(groupByDay(undefined, NOW)).toEqual([]);
  });
});

describe('the system actor', () => {
  it('is the purge: no admin id and the address system', () => {
    expect(isSystemActor({ admin_id: null, admin_email: 'system' })).toBe(true);
    expect(isSystemActor({ admin_id: null, admin_email: ' System ' })).toBe(true);
    expect(isSystemActor({ admin_id: 'a1', admin_email: 'system' })).toBe(false);
    expect(isSystemActor({ admin_id: null, admin_email: 'x@y.com' })).toBe(false);
    expect(isSystemActor(null)).toBe(false);
  });
  it('is shown as System, other rows keep their address', () => {
    expect(actorText({ admin_id: null, admin_email: 'system' })).toBe('System');
    expect(actorText({ admin_id: 'a1', admin_email: 'su@x.com' })).toBe('su@x.com');
    expect(actorText({})).toBe('');
  });
});

describe('actionTone', () => {
  it('marks removals and refusals red', () => {
    expect(actionTone('deleted_user')).toBe('red');
    expect(actionTone('user_held')).toBe('red');
    expect(actionTone('admin_login_failed')).toBe('red');
    expect(actionTone('user_note_deleted')).toBe('red');
    expect(actionTone('tag_deleted')).toBe('red');
    expect(actionTone('user_removed_for_good')).toBe('red');
    expect(actionTone('user_restored')).toBe('jade');
    expect(actionTone('plans_update')).toBe('jade');
    expect(actionTone(undefined)).toBe('jade');
  });
});

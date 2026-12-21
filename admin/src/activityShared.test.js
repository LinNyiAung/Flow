import { describe, it, expect } from 'vitest';
import {
  LOG_KINDS, actionName, actionTone, activitySentence, actorText, emptyLogText, groupByDay, isSystemActor, logQuery,
} from './activityShared';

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
  it('names the Growth and Money downloads', () => {
    expect(actionName('funnel_exported')).toBe('Sign-up funnel downloaded');
    expect(actionName('renewals_exported')).toBe('Renewals list downloaded');
    expect(actionName('bookkeeping_exported')).toBe('Bookkeeping file downloaded');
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

describe('LOG_KINDS', () => {
  it('has the four tabs, with no "Opened people" tab', () => {
    expect(LOG_KINDS.map((k) => k.value)).toEqual(['', 'changes', 'sign_ins', 'downloads']);
    expect(LOG_KINDS.map((k) => k.label)).toEqual(['Everything', 'Changes', 'Sign-ins', 'Downloads']);
  });
});

describe('logQuery', () => {
  it('leaves kind out for Everything (an empty kind is refused by the server)', () => {
    const q = logQuery({ kind: '' });
    expect('kind' in q).toBe(false);
    expect(q).toEqual({ skip: 0, limit: 50 });
  });
  it('combines the kind with the other filters and with paging', () => {
    expect(logQuery({ page: 2, kind: 'sign_ins', action: 'admin_login', adminEmail: 'a@x.com', userEmail: 'b@x.com' }))
      .toEqual({ skip: 100, limit: 50, action: 'admin_login', admin_email: 'a@x.com', user_email: 'b@x.com', kind: 'sign_ins' });
  });
  it('drops a kind the server does not know', () => {
    expect('kind' in logQuery({ kind: 'opened_people' })).toBe(false);
  });
});

describe('emptyLogText', () => {
  it('names the tab', () => {
    expect(emptyLogText('sign_ins', true)).toBe('No sign-ins match these filters');
    expect(emptyLogText('downloads', false)).toBe('No downloads yet');
    expect(emptyLogText('', true)).toBe('No activity matches these filters');
    expect(emptyLogText('', false)).toBe('No activity logs found');
  });
});

describe('activitySentence', () => {
  it('gives who, what and the person as logged', () => {
    expect(activitySentence({ admin_id: 1, admin_email: 'boss@x.com', action: 'plans_update', target_user_email: 'p@x.com' }))
      .toEqual({ who: 'boss@x.com', action: 'Plans changed', on: 'p@x.com' });
  });
  it('says System for the job and leaves the person empty when there is none', () => {
    expect(activitySentence({ admin_id: null, admin_email: 'system', action: 'user_removed_for_good' }))
      .toEqual({ who: 'System', action: 'User removed for good', on: '' });
  });
  it('names the new job and alert actions', () => {
    expect(actionName('job_run_now')).toBe('Job run now');
    expect(actionName('alert_test_sent')).toBe('Test alert sent');
  });
});

describe('Round E action names', () => {
  it('names every new action in plain words', () => {
    const names = {
      upgrade_request_assigned: 'Upgrade request assigned',
      feedback_assigned: 'Feedback assigned',
      feedback_reply_sent: 'Feedback reply sent',
      group_created: 'Saved group added',
      group_updated: 'Saved group changed',
      group_deleted: 'Saved group deleted',
      broadcast_test_sent: 'Test broadcast sent',
      plans_change_undone: 'Plans change undone',
      app_control_change_undone: 'App control change undone',
      announcement_change_undone: 'Announcement change undone',
      plan_schedule_created: 'Plan change scheduled',
      plan_schedule_cancelled: 'Scheduled plan change cancelled',
      plan_schedule_started: 'Scheduled plan change started',
      plan_schedule_ended: 'Scheduled plan change ended',
      plan_schedule_missed: 'Scheduled plan change missed',
      plan_schedule_failed: 'Scheduled plan change failed',
    };
    for (const [code, name] of Object.entries(names)) expect(actionName(code)).toBe(name);
  });
  it('shows deletions in red', () => {
    expect(actionTone('group_deleted')).toBe('red');
    expect(actionTone('plan_schedule_failed')).toBe('red');
    expect(actionTone('group_created')).toBe('jade');
  });
});

import { describe, it, expect } from 'vitest';
import { mergePage, familyRefText, membersText, roleLine, roleBadgeText, deletionsText, inviteStatusText, averageText, roleWord } from './familyBooksShared';

describe('membersText', () => {
  it('writes members, placeholders and read-only', () => {
    expect(membersText({ members: 4, placeholders: 1, read_only: false })).toBe('4 + 1 placeholder');
    expect(membersText({ members: 5, placeholders: 0, read_only: false })).toBe('5');
    expect(membersText({ members: 2, placeholders: 0, read_only: true })).toBe('2 · read-only');
    expect(membersText({ members: 3, placeholders: 2, read_only: true })).toBe('3 + 2 placeholders · read-only');
  });
  it('works for a person\'s family ref (no read_only)', () => {
    expect(membersText({ members: 3, placeholders: 0 })).toBe('3');
  });
});

describe('roleLine', () => {
  it('words each kind of member', () => {
    expect(roleLine({ kind: 'placeholder', status: 'active' })).toBe('Placeholder · no account');
    expect(roleLine({ kind: 'account', role: 'owner', status: 'active' })).toBe('Owner · their plan covers the family');
    expect(roleLine({ kind: 'account', role: 'admin', status: 'active' })).toBe('Admin · invites and manages members');
    expect(roleLine({ kind: 'account', role: 'member', status: 'active' })).toBe('Member');
    expect(roleLine({ kind: 'account', role: null, status: 'active' })).toBe('Member');
  });
  it('says when a former member left', () => {
    expect(roleLine({ kind: 'account', status: 'former', left_at: '2026-12-03T03:00:00Z' })).toBe('Left 3 Dec');
    expect(roleLine({ kind: 'placeholder', status: 'former', left_at: '2026-12-03T03:00:00Z' })).toBe('Left 3 Dec');
  });
});

describe('roleBadgeText and roleWord', () => {
  it('badges only active people with accounts', () => {
    expect(roleBadgeText({ kind: 'account', role: 'owner', status: 'active' })).toBe('Owner');
    expect(roleBadgeText({ kind: 'account', role: 'admin', status: 'active' })).toBe('Admin');
    expect(roleBadgeText({ kind: 'account', role: 'member', status: 'active' })).toBe('Member');
    expect(roleBadgeText({ kind: 'placeholder', status: 'active' })).toBe('Placeholder');
    expect(roleBadgeText({ kind: 'account', status: 'former' })).toBe('');
    expect(roleWord('owner')).toBe('Owner');
    expect(roleWord('whatever')).toBe('Member');
  });
});

describe('deletionsText', () => {
  it('lists the kinds that are not zero', () => {
    expect(deletionsText({ total: 7, by_type: { entry: 5, move: 0, goal: 1, budget: 1 } })).toBe('7 in the last 30 days: 5 entries, 1 goal, 1 budget');
    expect(deletionsText({ total: 1, by_type: { goal: 1 } })).toBe('1 in the last 30 days: 1 goal');
  });
  it('says so when nothing was deleted', () => {
    expect(deletionsText({ total: 0, by_type: {} })).toBe('Nothing deleted in the last 30 days');
    expect(deletionsText(null)).toBe('Nothing deleted in the last 30 days');
  });
});

describe('inviteStatusText', () => {
  it('words each status', () => {
    expect(inviteStatusText({ status: 'pending', expires_at: '2026-12-28T03:00:00Z' })).toBe('Waiting · expires 28 Dec');
    expect(inviteStatusText({ status: 'expired', expires_at: '2026-12-10T03:00:00Z' })).toBe('Expired 10 Dec');
    expect(inviteStatusText({ status: 'accepted' })).toBe('Accepted');
    expect(inviteStatusText({ status: 'declined' })).toBe('Declined');
    expect(inviteStatusText({ status: 'cancelled' })).toBe('Cancelled');
  });
});

describe('mergePage', () => {
  const prev = { key: 'a', items: [{ id: '1' }, { id: '2' }], hasMore: true };
  it('adds a page for the same query and drops duplicates', () => {
    const next = mergePage(prev, 'a', [{ id: '2' }, { id: '3' }], 2);
    expect(next.items.map((x) => x.id)).toEqual(['1', '2', '3']);
    expect(next.hasMore).toBe(true);
    expect(mergePage(prev, 'a', [{ id: '3' }], 2).hasMore).toBe(false);
  });
  it('drops a late page when the query changed', () => {
    const changed = { key: 'b', items: [{ id: '9' }], hasMore: false };
    expect(mergePage(changed, 'a', [{ id: '3' }], 2)).toBe(changed);
  });
});

describe('familyRefText', () => {
  it('says members and placeholders', () => {
    expect(familyRefText({ members: 3, placeholders: 0 })).toBe('3 members');
    expect(familyRefText({ members: 1, placeholders: 1 })).toBe('1 member, 1 placeholder');
    expect(familyRefText({ members: 4, placeholders: 2 })).toBe('4 members, 2 placeholders');
  });
});

describe('averageText', () => {
  it('rounds to one decimal', () => {
    expect(averageText(2.8333)).toBe('2.8');
    expect(averageText(0)).toBe('0.0');
    expect(averageText(undefined)).toBe('0.0');
  });
});

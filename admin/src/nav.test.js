import { describe, it, expect } from 'vitest';
import { NAV_GROUPS, NAV_FOOTER, navFor, allPages, roleText } from './nav';

describe('roleText', () => {
  it('uses the design words', () => {
    expect(roleText('super_admin')).toBe('Super admin');
    expect(roleText('admin')).toBe('Admin');
    expect(roleText('moderator')).toBe('Moderator · view only');
    expect(roleText(undefined)).toBe('');
  });
});

const TAB_IDS = [
  'overview', 'users', 'upgrade-requests', 'family-books', 'feedback', 'renewals', 'funnel', 'broadcast', 'groups', 'app-control', 'app-versions', 'plans',
  'currencies', 'categories', 'texts', 'numbers', 'ko-toe-pwar', 'ai', 'ai-usage', 'money', 'admins', 'logs', 'jobs', 'health', 'alerts', 'settings',
];
const OWNER_IDS = ['money', 'admins', 'logs', 'jobs', 'health', 'alerts'];
const idsOf = (groups) => groups.flatMap((g) => g.items.map((i) => i.id));

describe('NAV_GROUPS', () => {
  it('lists every tab exactly once across the groups and the footer', () => {
    const all = [...idsOf(NAV_GROUPS), ...NAV_FOOTER.map((i) => i.id)];
    expect([...all].sort()).toEqual([...TAB_IDS].sort());
  });

  it('keeps the design order and labels', () => {
    expect(NAV_GROUPS.map((g) => g.title)).toEqual(['', 'People', 'Growth', 'Messaging', 'App', 'AI', 'Owner']);
    const labels = NAV_GROUPS.flatMap((g) => g.items.map((i) => i.label));
    expect(labels).toEqual([
      'Overview', 'Users', 'Upgrade requests', 'Family books', 'Feedback', 'Renewals', 'Sign-up funnel', 'Broadcast', 'Saved groups', 'App control', 'App versions', 'Plans',
      'Currencies', 'Categories', 'Texts', 'Numbers & times', 'Ko Toe Pwar', 'AI providers', 'AI usage & costs', 'Money', 'Admins',
      'Activity log', 'Background jobs', 'Server health', 'Alerts & summary',
    ]);
  });

  it('gives every item an icon', () => {
    [...NAV_GROUPS.flatMap((g) => g.items), ...NAV_FOOTER].forEach((i) => expect(i.icon).toBeTruthy());
  });
});

describe('navFor', () => {
  it.each(['moderator', 'admin'])('hides the Owner group from a %s', (role) => {
    const groups = navFor(role);
    expect(groups.map((g) => g.title)).not.toContain('Owner');
    const ids = idsOf(groups);
    OWNER_IDS.forEach((id) => expect(ids).not.toContain(id));
    expect(ids).toContain('users');
  });

  it.each(['moderator', 'admin', 'super_admin'])('shows the Growth group to a %s', (role) => {
    const growth = navFor(role).find((g) => g.title === 'Growth');
    expect(growth.items.map((i) => i.id)).toEqual(['renewals', 'funnel']);
  });

  it('shows the Owner group to a super admin', () => {
    const owner = navFor('super_admin').find((g) => g.title === 'Owner');
    expect(owner.items.map((i) => i.id)).toEqual(OWNER_IDS);
  });

  it('treats an unknown or missing role as not super', () => {
    expect(idsOf(navFor(undefined))).not.toContain('money');
    expect(idsOf(navFor('whatever'))).not.toContain('money');
  });

  it('drops a group that ends up empty', () => {
    navFor('admin').forEach((g) => expect(g.items.length).toBeGreaterThan(0));
  });
});

describe('Saved groups', () => {
  it.each(['moderator', 'admin', 'super_admin'])('sits after Broadcast in Messaging for a %s', (role) => {
    const messaging = navFor(role).find((g) => g.title === 'Messaging');
    expect(messaging.items.map((i) => i.id)).toEqual(['broadcast', 'groups']);
  });
});

describe('allPages', () => {
  it('is the role-filtered items in nav order, then Settings, each with its group title', () => {
    const pages = allPages('admin');
    expect(pages.map((p) => p.id)).toEqual([...idsOf(navFor('admin')), 'settings']);
    expect(pages.find((p) => p.id === 'users').group).toBe('People');
    expect(pages.find((p) => p.id === 'settings').group).toBe('');
  });

  it('keeps Owner pages out for admins and in for a super admin', () => {
    expect(allPages('admin').map((p) => p.id)).not.toContain('logs');
    expect(allPages('super_admin').map((p) => p.id)).toContain('logs');
  });
});

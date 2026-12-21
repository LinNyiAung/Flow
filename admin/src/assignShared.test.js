import { describe, it, expect } from 'vitest';
import { assignMenu, assigneeText, firstName, initials, isMine, requestTabs } from './assignShared';

describe('initials and names', () => {
  it('takes two letters, or a question mark', () => {
    expect(initials('Su Myat')).toBe('SM');
    expect(initials('')).toBe('?');
    expect(initials(null)).toBe('?');
  });
  it('gives the first name', () => {
    expect(firstName('Su Myat')).toBe('Su');
    expect(firstName('')).toBe('');
  });
  it('says who has it', () => {
    expect(assigneeText({ id: 'a', name: 'Su Myat' })).toBe('Su Myat');
    expect(assigneeText(null)).toBe('Not assigned');
    expect(assigneeText(undefined)).toBe('Not assigned');
  });
});

describe('isMine', () => {
  it('compares the assignee with the signed-in admin', () => {
    expect(isMine({ assigned_to: { id: 'a' } }, 'a')).toBe(true);
    expect(isMine({ assigned_to: { id: 'b' } }, 'a')).toBe(false);
    expect(isMine({ assigned_to: null }, 'a')).toBe(false);
    expect(isMine({ assigned_to: { id: 'a' } }, undefined)).toBe(false);
  });
});

describe('requestTabs', () => {
  it('hides Mine from moderators', () => {
    const tabs = requestTabs('moderator', { pending: 4, mine: null });
    expect(tabs.map((t) => t.value)).toEqual(['pending', 'done', 'dismissed']);
    expect(tabs[0].count).toBe(4);
  });
  it('shows Mine to admins with its count', () => {
    const tabs = requestTabs('admin', { pending: 4, mine: 1 });
    expect(tabs.map((t) => t.value)).toEqual(['pending', 'mine', 'done', 'dismissed']);
    expect(tabs[0].count).toBe(4);
    expect(tabs[1].count).toBe(1);
    expect(tabs[1].label).toBe('Mine');
  });
  it('leaves a count out until it is known', () => {
    expect(requestTabs('admin', null)[0].count).toBeUndefined();
  });
});

describe('assignMenu', () => {
  it('offers take-it while it is not mine, and unassign while it has someone', () => {
    expect(assignMenu({ assigned_to: { id: 'b' } }, 'a')).toEqual(['me', 'pick', 'none']);
    expect(assignMenu({ assigned_to: { id: 'a' } }, 'a')).toEqual(['pick', 'none']);
    expect(assignMenu({ assigned_to: null }, 'a')).toEqual(['me', 'pick']);
  });
});

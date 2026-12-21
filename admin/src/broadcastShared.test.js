import { describe, expect, it } from 'vitest';
import {
  HOLD_MS, UNDO_HINT, groupReachText, holdText, scheduledToastText, targetLabel, testSentText, typeLabel, undoDeadline,
} from './broadcastShared';

describe('labels', () => {
  it('uses the design words', () => {
    expect(targetLabel('all')).toBe('Everyone');
    expect(targetLabel('paid')).toBe('Paid');
    expect(typeLabel('system_broadcast')).toBe('System message');
    expect(typeLabel('admin_announcement')).toBe('Announcement');
  });
  it('shows an unknown value as it is', () => {
    expect(targetLabel('vip')).toBe('vip');
  });
  it('reads a history row, plan targets unchanged', () => {
    expect(targetLabel({ target: 'all' })).toBe('Everyone');
    expect(targetLabel({ target: 'plus', group_name: null })).toBe('Plus');
    expect(targetLabel({ target: 'vip' })).toBe('vip');
  });
  it('names the saved group a row went to', () => {
    expect(targetLabel({ target: 'group', group_name: 'Plus ending in 7 days' })).toBe('Saved group: Plus ending in 7 days');
    expect(targetLabel({ target: 'group', group_name: null })).toBe('Saved group');
  });
});

describe('testSentText', () => {
  it('counts phones', () => {
    expect(testSentText(2)).toBe('Sent to your app inbox and 2 phones.');
    expect(testSentText(1)).toBe('Sent to your app inbox and 1 phone.');
    expect(testSentText(0)).toBe('Sent to your app inbox. No phone is signed in with your account, so no push went out.');
    expect(testSentText(undefined)).toBe('Sent to your app inbox. No phone is signed in with your account, so no push went out.');
  });
});

describe('holdText and scheduledToastText', () => {
  it('says who and how long', () => {
    expect(holdText(12480, 10)).toBe('Sending to 12,480 people in 10 s');
    expect(holdText(1, 4)).toBe('Sending to 1 person in 4 s');
  });
  it('shows the Yangon time', () => {
    expect(scheduledToastText('everyone', '2026-12-21T11:30:00Z')).toBe('Broadcast scheduled for everyone at 6:00 PM');
  });
  it('has the hint', () => {
    expect(UNDO_HINT).toBe("You can undo for 10 seconds after it's scheduled or sent.");
  });
});

describe('groupReachText', () => {
  it('reads the count answer', () => {
    expect(groupReachText({ count: 1240, with_push: 980 })).toBe('Reaches about 1,240 people (980 with a phone)');
    expect(groupReachText({ count: 1, with_push: 0 })).toBe('Reaches about 1 person (0 with a phone)');
    expect(groupReachText(null)).toBe('');
  });
});

describe('undoDeadline', () => {
  const arrived = 1_000_000;
  it('uses 10 seconds from arrival without a server deadline', () => {
    expect(undoDeadline(undefined, arrived)).toBe(arrived + HOLD_MS);
    expect(undoDeadline('not a date', arrived)).toBe(arrived + HOLD_MS);
  });
  it("follows the server's deadline when it is sooner", () => {
    const server = new Date(arrived + 8000).toISOString();
    expect(undoDeadline(server, arrived)).toBe(arrived + 8000);
  });
  it('never runs past 10 seconds from arrival, even if this clock is behind the server', () => {
    const server = new Date(arrived + 3_600_000).toISOString();
    expect(undoDeadline(server, arrived)).toBe(arrived + HOLD_MS);
  });
  it('is already over for a deadline in the past', () => {
    const server = new Date(arrived - 5000).toISOString();
    expect(undoDeadline(server, arrived)).toBe(arrived - 5000);
  });
});

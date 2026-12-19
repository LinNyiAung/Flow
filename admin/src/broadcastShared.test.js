import { describe, expect, it } from 'vitest';
import { targetLabel, typeLabel } from './broadcastShared';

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
});

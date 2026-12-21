import { describe, it, expect } from 'vitest';
import { secondsLeft, undoLabel } from './toastShared';

describe('secondsLeft', () => {
  const now = new Date('2026-12-21T05:00:00Z').getTime();
  it('counts whole seconds up, so 8 shows until it is under 8', () => {
    expect(secondsLeft(now + 8000, now)).toBe(8);
    expect(secondsLeft(now + 7100, now)).toBe(8);
    expect(secondsLeft(now + 1, now)).toBe(1);
  });
  it('stops at zero', () => {
    expect(secondsLeft(now, now)).toBe(0);
    expect(secondsLeft(now - 5000, now)).toBe(0);
  });
  it('reads an ISO time and a Date', () => {
    expect(secondsLeft('2026-12-21T05:00:10Z', now)).toBe(10);
    expect(secondsLeft(new Date(now + 3000), now)).toBe(3);
  });
  it('is zero for nothing usable', () => {
    expect(secondsLeft(null, now)).toBe(0);
    expect(secondsLeft('nope', now)).toBe(0);
  });
});

describe('undoLabel', () => {
  it('adds the seconds left', () => {
    expect(undoLabel('Undo', 8)).toBe('Undo \u00b7 8');
    expect(undoLabel('Undo', null)).toBe('Undo');
  });
});

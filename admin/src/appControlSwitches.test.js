import { describe, it, expect } from 'vitest';
import {
  switchOn, pausedFromSwitch, describeChanges, changesSummary, testerInitials, SWITCH_HELP,
} from './appControlSwitches';

const draft = (over = {}) => ({
  switches: {
    chat: { paused: false, en: '', my: '' },
    custom_reports: { paused: false, en: '', my: '' },
    ...(over.switches ?? {}),
  },
  maintenance: { on: false, en: '', my: '', backBy: '', testers: '', ...(over.maintenance ?? {}) },
});
const nameOf = (k) => ({ chat: 'Chat', custom_reports: 'Custom reports' }[k] ?? k);

describe('switch polarity', () => {
  it('shows a running feature as on and a paused one as off', () => {
    expect(switchOn(false)).toBe(true);
    expect(switchOn(true)).toBe(false);
  });
  it('turns the switch position back into the server paused value', () => {
    expect(pausedFromSwitch(true)).toBe(false);
    expect(pausedFromSwitch(false)).toBe(true);
  });
  it('round-trips for both values', () => {
    for (const paused of [true, false]) expect(pausedFromSwitch(switchOn(paused))).toBe(paused);
  });
});

describe('describeChanges', () => {
  it('is empty when nothing changed', () => {
    expect(describeChanges(draft(), draft(), nameOf)).toEqual([]);
  });
  it('says what a switch became', () => {
    const now = draft({ switches: { custom_reports: { paused: true, en: '', my: '' } } });
    expect(describeChanges(draft(), now, nameOf)).toEqual(['Custom reports off']);
    expect(describeChanges(now, draft(), nameOf)).toEqual(['Custom reports on']);
  });
  it('lists message, maintenance and tester edits', () => {
    const now = draft({
      switches: { chat: { paused: false, en: 'Back soon', my: '' } },
      maintenance: { on: true, testers: 'a@b.co' },
    });
    expect(describeChanges(draft(), now, nameOf)).toEqual(['Chat message', 'Maintenance on', 'Testers']);
  });
  it('handles missing drafts', () => {
    expect(describeChanges(null, draft(), nameOf)).toEqual([]);
  });
});

describe('changesSummary', () => {
  it('is empty with no changes', () => expect(changesSummary([])).toBe(''));
  it('counts singular and plural', () => {
    expect(changesSummary(['Chat off'])).toBe('1 unsaved change: Chat off');
    expect(changesSummary(['Chat off', 'Testers'])).toBe('2 unsaved changes: Chat off, Testers');
  });
});

describe('testerInitials', () => {
  it('uses the first two words of the name part', () => {
    expect(testerInitials('lin.nyi@x.com')).toBe('LN');
    expect(testerInitials('su_myat@x.com')).toBe('SM');
  });
  it('uses two letters of a single word', () => expect(testerInitials('lin@x.com')).toBe('LI'));
  it('falls back for junk', () => {
    expect(testerInitials('')).toBe('?');
    expect(testerInitials(null)).toBe('?');
  });
});

describe('SWITCH_HELP', () => {
  it('has a line for every switch group key', () => {
    for (const k of ['chat', 'voice', 'receipts', 'budget_ideas', 'reports', 'custom_reports', 'translation', 'signups', 'free_trial', 'family_new']) {
      expect(SWITCH_HELP[k]).toBeTruthy();
    }
  });
});

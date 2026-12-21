import { describe, it, expect } from 'vitest';
import { REFUSAL_TEXT, actionErrorMessage, refusalText } from './refusals';

const ROUND_E_CODES = [
  'not_assignable', 'request_already_handled', 'changed', 'not_offered', 'invalid_rules', 'group_exists', 'too_many_groups',
  'group_not_found', 'no_app_account', 'too_many_tests', 'changed_since', 'use_end_now', 'nothing_to_undo', 'already_undone',
  'price_needs_super_admin', 'not_schedulable', 'no_changes', 'schedule_overlap', 'not_scheduled', 'not_running',
];

describe('Round E refusals', () => {
  it('has a sentence for every new code', () => {
    for (const code of ROUND_E_CODES) {
      expect(REFUSAL_TEXT[code], code).toBeTruthy();
      expect(REFUSAL_TEXT[code]).toMatch(/[.?]$/);
    }
  });
  it('says the agreed words', () => {
    expect(refusalText('not_assignable')).toBe('That person is not an admin who can take this.');
    expect(refusalText('too_many_tests')).toBe('You can send 20 tests an hour. Try again later.');
  });
  it('says a change was already undone', () => {
    expect(actionErrorMessage({ detail: { code: 'already_undone', message: 'x' }, message: 'm' })).toBe('This change was already undone.');
  });
  it('falls back to the server text for an unknown code', () => {
    expect(refusalText('mystery', 'Server said no')).toBe('Server said no');
  });
  it('keeps the server text where it says more than our sentence', () => {
    expect(actionErrorMessage({ detail: { code: 'invalid_rules', message: 'Rule 2: joined must be 1 to 3650' } })).toBe('Rule 2: joined must be 1 to 3650');
    expect(actionErrorMessage({ detail: { code: 'changed_since', message: 'Someone saved Plans since you opened it (Su, 10:31).' } })).toBe('Someone saved Plans since you opened it (Su, 10:31).');
    expect(actionErrorMessage({ detail: { code: 'changed_since' } })).toBe('Someone changed this since you opened it. Reload, then make your change again.');
  });
  it('shows the server sentence for a price refusal, and a neutral one without it', () => {
    expect(actionErrorMessage({ detail: { code: 'price_needs_super_admin', message: 'Only a super admin can undo a price change.' } })).toBe('Only a super admin can undo a price change.');
    expect(actionErrorMessage({ detail: { code: 'price_needs_super_admin' } })).toBe('Only a super admin can change or undo a price.');
  });
  it('turns a 409 detail into the sentence', () => {
    expect(actionErrorMessage({ detail: { code: 'request_already_handled' }, message: 'x' })).toBe('That request was already handled.');
    expect(actionErrorMessage({ detail: { code: 'nothing_here' }, message: 'Plain message' })).toBe('Plain message');
  });
});

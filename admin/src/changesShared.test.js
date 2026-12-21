import { describe, it, expect } from 'vitest';
import {
  changeLines, undoneText, changedSinceText, whoText, historyNote, changedSinceSave, undoErrorText,
  withBase, baseOf, undoUntil, mergePage, UNDO_SECONDS, touchesPrice, mayOfferUndo,
} from './changesShared';

const plans = (items) => ({ area: 'plans', items });
const app = (items) => ({ area: 'app_control', items });

describe('changeLines, Plans', () => {
  it('shows a counted limit with its period once', () => {
    const c = plans([{ key: 'pro.limits.chat', before: { mode: 'counted', quota: 500, period: 'month' }, after: { mode: 'counted', quota: 600, period: 'month' } }]);
    expect(changeLines(c)).toEqual(['Pro \u00b7 Chat 500 \u2192 600 a month']);
  });
  it('shows a different period or mode in full', () => {
    const c = plans([{ key: 'plus.limits.reports', before: { mode: 'locked', quota: null, period: null }, after: { mode: 'counted', quota: 4, period: 'week' } }]);
    expect(changeLines(c)).toEqual(['Plus \u00b7 Reports Locked \u2192 4 a week']);
  });
  it('shows a monthly price in kyat', () => {
    const c = plans([{ key: 'pro.price_monthly_mmk', before: 9000, after: 7500 }]);
    expect(changeLines(c)).toEqual(['Pro \u00b7 Monthly price 9,000 \u2192 7,500 Ks']);
  });
  it('says a price was not set', () => {
    const c = plans([{ key: 'plus.price_yearly_mmk', before: null, after: 50000 }]);
    expect(changeLines(c)).toEqual(['Plus \u00b7 Yearly price not set \u2192 50,000 Ks']);
  });
  it('shows a cost cap in dollars', () => {
    expect(changeLines(plans([{ key: 'plus.cost_cap_usd', before: 1, after: 2 }]))).toEqual(['Plus \u00b7 Cost cap $1 \u2192 $2']);
  });
  it('shows family sizes', () => {
    expect(changeLines(plans([{ key: 'pro.family_max_members', before: 4, after: 6 }]))).toEqual(['Pro \u00b7 Family members 4 \u2192 6']);
    expect(changeLines(plans([{ key: 'pro.family_max_placeholders', before: 2, after: 3 }]))).toEqual(['Pro \u00b7 Placeholders 2 \u2192 3']);
  });
  it('says a contact text changed, without the text', () => {
    expect(changeLines(plans([{ key: 'upgrade_contact.en', before: 'a', after: 'b' }]))).toEqual(['Contact \u00b7 English changed']);
    expect(changeLines(plans([{ key: 'upgrade_contact.my', before: 'a', after: 'b' }]))).toEqual(['Contact \u00b7 Myanmar changed']);
    expect(changeLines(plans([{ key: 'owner_contact.viber', before: '1', after: '2' }]))).toEqual(['Your contact \u00b7 Viber number changed']);
  });
  it('gives one line for each item, and still a line for a key it does not know', () => {
    const c = plans([
      { key: 'pro.cost_cap_usd', before: 3, after: 4 },
      { key: 'weird.key', before: 1, after: 2 },
    ]);
    expect(changeLines(c)).toEqual(['Pro \u00b7 Cost cap $3 \u2192 $4', 'Changed weird.key']);
  });
});

describe('changeLines, App control', () => {
  it('says a switch went off and back on', () => {
    expect(changeLines(app([{ key: 'switches.custom_reports.paused', before: false, after: true }]))).toEqual(['Custom reports switched off for everyone']);
    expect(changeLines(app([{ key: 'switches.voice.paused', before: true, after: false }]))).toEqual(['Voice switched back on']);
  });
  it('uses the switch names it is given', () => {
    const ctx = { switchName: (k) => (k === 'budget_ideas' ? 'Budget ideas' : null) };
    expect(changeLines(app([{ key: 'switches.budget_ideas.paused', before: false, after: true }]), ctx)).toEqual(['Budget ideas switched off for everyone']);
  });
  it('gives one line for a switch message in both languages', () => {
    const c = app([
      { key: 'switches.chat.message_en', before: '', after: 'x' },
      { key: 'switches.chat.message_my', before: '', after: 'y' },
    ]);
    expect(changeLines(c)).toEqual(['Chat message changed']);
  });
  it('covers maintenance and testers', () => {
    expect(changeLines(app([{ key: 'maintenance.on', before: false, after: true }]))).toEqual(['Maintenance turned on']);
    expect(changeLines(app([{ key: 'maintenance.on', before: true, after: false }]))).toEqual(['Maintenance turned off']);
    const msg = app([{ key: 'maintenance.message_en', before: '', after: 'x' }, { key: 'maintenance.message_my', before: '', after: 'y' }]);
    expect(changeLines(msg)).toEqual(['Maintenance message changed']);
    expect(changeLines(app([{ key: 'maintenance.back_by', before: null, after: '2026-12-22T00:00:00Z' }]))).toEqual(['Maintenance back-by time changed']);
    expect(changeLines(app([{ key: 'maintenance.testers', before: ['a@b.co'], after: [] }]))).toEqual(['Testers changed']);
  });
});

describe('changeLines, announcements', () => {
  const area = 'announcements';
  it('cuts the text at 25 characters (as the brief\u2019s example shows)', () => {
    const c = { area, items: [{ key: 'announcement:7', before: null, after: { text_en: 'Thingyan holiday hours are changing' } }] };
    expect(changeLines(c)).toEqual(['Announcement \u201cThingyan holiday hours ar\u2026\u201d created']);
  });
  it('does not cut a short text', () => {
    const c = { area, items: [{ key: 'announcement:7', before: { text_en: 'Hello' }, after: { text_en: 'Hello!' } }] };
    expect(changeLines(c)).toEqual(['Announcement \u201cHello!\u201d edited']);
  });
  it('says deleted using the earlier text', () => {
    const c = { area, items: [{ key: 'announcement:7', before: { text_en: 'Bye' }, after: null }] };
    expect(changeLines(c)).toEqual(['Announcement \u201cBye\u201d deleted']);
  });
});

describe('undoneText', () => {
  it('names who and the Yangon day', () => {
    expect(undoneText({ admin_name: 'Lin', created_at: '2026-12-02T04:00:00Z' })).toBe('Undone by Lin, 2 Dec');
  });
  it('uses the Yangon day, not the UTC one', () => {
    expect(undoneText({ admin_name: 'Lin', created_at: '2026-12-02T18:00:00Z' })).toBe('Undone by Lin, 3 Dec');
  });
});

describe('changedSinceText', () => {
  it('writes one sentence for a field', () => {
    const f = [{ key: 'pro.limits.chat', changed_by: 'Su Myat', changed_at: '2026-12-03T04:00:00Z' }];
    expect(changedSinceText(f)).toBe('Pro chat was changed again on 3 Dec by Su Myat. Change it by hand.');
  });
  it('writes one sentence per field and says what the value is now', () => {
    const f = [
      { key: 'pro.price_monthly_mmk', now: 8000, changed_by: 'Su', changed_at: '2026-12-03T04:00:00Z' },
      { key: 'switches.voice.paused', now: true, changed_by: null, changed_at: null },
    ];
    expect(changedSinceText(f)).toBe(
      'Pro monthly price was changed again on 3 Dec by Su (now 8,000 Ks). Change it by hand. '
      + 'Voice was changed again (now switched off). Change it by hand.',
    );
  });
  it('is empty without fields', () => expect(changedSinceText([])).toBe(''));
});

describe('whoText and historyNote', () => {
  it('prefers the name', () => {
    expect(whoText({ admin_name: 'Lin', admin_email: 'l@x.co' })).toBe('Lin');
    expect(whoText({ admin_name: null, admin_email: 'l@x.co' })).toBe('l@x.co');
  });
  it('says when the list begins', () => {
    expect(historyNote('2026-12-21T03:00:00Z')).toBe('Changes before 21 Dec 2026 are in the Activity log.');
    expect(historyNote(null)).toBe('Changes made before this list began are in the Activity log.');
  });
});

describe('save and undo errors', () => {
  const stale = { status: 409, detail: { code: 'changed_since', message: 'Someone saved Plans since you opened it (Su Myat, 10:31). Reload to see it, then make your change again.' } };
  it('takes the server message for a stale save', () => {
    expect(changedSinceSave(stale)).toBe(stale.detail.message);
  });
  it('is null for anything else', () => {
    expect(changedSinceSave({ status: 422, detail: 'bad' })).toBeNull();
    expect(changedSinceSave({ status: 409, detail: { code: 'nothing_to_undo', message: 'x' } })).toBeNull();
    expect(changedSinceSave(null)).toBeNull();
  });
  it('shows the changed fields for a refused undo', () => {
    const err = { status: 409, message: 'm', detail: { code: 'changed_since', message: 'server', fields: [{ key: 'pro.limits.chat', changed_by: 'Su Myat', changed_at: '2026-12-03T04:00:00Z' }] } };
    expect(undoErrorText(err)).toBe('Pro chat was changed again on 3 Dec by Su Myat. Change it by hand.');
  });
  it('falls back to the refusal sentence', () => {
    const err = { status: 409, message: 'm', detail: { code: 'nothing_to_undo', message: 'x' } };
    expect(undoErrorText(err)).toBe('This change has nothing left to undo.');
  });
});

describe('the base of a save', () => {
  it('always sends base_change_id, null included', () => {
    expect(withBase({ a: 1 }, null)).toEqual({ a: 1, base_change_id: null });
    expect(withBase({ a: 1 }, undefined)).toEqual({ a: 1, base_change_id: null });
    expect(withBase({ a: 1 }, 'c9')).toEqual({ a: 1, base_change_id: 'c9' });
    expect('base_change_id' in withBase({}, undefined)).toBe(true);
  });
  it('takes the base from the answer that carries the values', () => {
    expect(baseOf({ head_change_id: 'c4' })).toBe('c4');
    expect(baseOf({})).toBeNull();
    expect(baseOf(null)).toBeNull();
  });
  it('gives an Undo window of 10 seconds', () => {
    expect(UNDO_SECONDS).toBe(10);
    expect(undoUntil(1000)).toBe(11000);
  });
});

describe('price changes and Undo', () => {
  it('finds a price by its key, not its label', () => {
    expect(touchesPrice([{ key: 'pro.price_monthly_mmk' }])).toBe(true);
    expect(touchesPrice([{ key: 'plus.cost_cap_usd' }, { key: 'plus.price_yearly_mmk' }])).toBe(true);
    expect(touchesPrice([{ key: 'pro.limits.chat', label: 'Monthly price (MMK)' }, { label: 'Price list' }])).toBe(false);
    expect(touchesPrice([])).toBe(false);
    expect(touchesPrice(undefined)).toBe(false);
  });
  it('offers the toast Undo for a price change only to a super admin', () => {
    const price = [{ key: 'pro.price_monthly_mmk' }];
    const other = [{ key: 'pro.limits.chat' }];
    expect(mayOfferUndo(price, 'admin')).toBe(false);
    expect(mayOfferUndo(price, 'super_admin')).toBe(true);
    expect(mayOfferUndo(other, 'admin')).toBe(true);
    expect(mayOfferUndo(other, 'moderator')).toBe(false);
  });
});

describe('mergePage', () => {
  it('adds new rows and skips ones already shown', () => {
    expect(mergePage([{ id: 'a' }, { id: 'b' }], [{ id: 'b' }, { id: 'c' }]).map((x) => x.id)).toEqual(['a', 'b', 'c']);
  });
});

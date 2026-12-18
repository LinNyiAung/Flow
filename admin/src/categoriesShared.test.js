import { describe, expect, it } from 'vitest';
import { CATEGORY_ICON_KEYS, draftChanged, filterMains, iconChoices, subCountLabel } from './categoriesShared';

const mains = [
  { id: 1, name: 'Food & drink', name_my: 'အစားအသောက်', icon: 'restaurant', subs: [{ id: 11, name: 'Tea shop' }, { id: 12, name: 'Groceries' }] },
  { id: 2, name: 'Transport', name_my: null, icon: 'bus', subs: [] },
];

describe('subCountLabel', () => {
  it('words zero, one and many', () => {
    expect(subCountLabel(0)).toBe('No subcategories');
    expect(subCountLabel(1)).toBe('1 subcategory');
    expect(subCountLabel(4)).toBe('4 subcategories');
    expect(subCountLabel(undefined)).toBe('No subcategories');
  });
});

describe('iconChoices', () => {
  it('keeps the app list and adds an unknown key', () => {
    expect(iconChoices('bus')).toBe(CATEGORY_ICON_KEYS);
    expect(iconChoices('rocket')).toEqual([...CATEGORY_ICON_KEYS, 'rocket']);
    expect(iconChoices(null)).toBe(CATEGORY_ICON_KEYS);
  });
});

describe('filterMains', () => {
  it('returns everything for an empty search', () => {
    expect(filterMains(mains, '')).toBe(mains);
    expect(filterMains(mains, '   ')).toBe(mains);
  });
  it('matches a name, a Myanmar name or a subcategory, ignoring case', () => {
    expect(filterMains(mains, 'TRANS').map((m) => m.id)).toEqual([2]);
    expect(filterMains(mains, 'tea').map((m) => m.id)).toEqual([1]);
    expect(filterMains(mains, 'အစား').map((m) => m.id)).toEqual([1]);
    expect(filterMains(mains, 'zzz')).toEqual([]);
  });
});

describe('draftChanged', () => {
  const cat = { name: 'Transport', name_my: null, icon: 'bus' };
  it('is false for the saved values, trimming spaces', () => {
    expect(draftChanged({ name: 'Transport ', nameMy: '', icon: 'bus' }, cat, true)).toBe(false);
  });
  it('is true when a box differs', () => {
    expect(draftChanged({ name: 'Trains', nameMy: '', icon: 'bus' }, cat, true)).toBe(true);
    expect(draftChanged({ name: 'Transport', nameMy: 'x', icon: 'bus' }, cat, true)).toBe(true);
    expect(draftChanged({ name: 'Transport', nameMy: '', icon: 'home' }, cat, true)).toBe(true);
  });
  it('ignores the icon for a sub', () => {
    expect(draftChanged({ name: 'Transport', nameMy: '', icon: 'home' }, cat, false)).toBe(false);
  });
  it('treats a new blank form as unchanged', () => {
    expect(draftChanged({ name: '', nameMy: '', icon: 'category' }, null, true)).toBe(false);
    expect(draftChanged({ name: 'A', nameMy: '', icon: 'category' }, null, true)).toBe(true);
  });
});

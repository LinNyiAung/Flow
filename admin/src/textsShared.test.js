import { describe, it, expect } from 'vitest';
import {
  matches, isChanged, groupByArea, areaSubtitle, saveLabel, pickArea, languagesText,
} from './textsShared';

const t = (key, area, over = {}) => ({ key, area, default: { en: `en ${key}`, my: `my ${key}` }, override: {}, ...over });

describe('matches', () => {
  it('matches everything for an empty search', () => expect(matches(t('a.b', 'A'), '')).toBe(true));
  it('searches key, default and edited text', () => {
    expect(matches(t('upgrade.title', 'A'), 'upgrade')).toBe(true);
    expect(matches(t('x', 'A'), 'en x')).toBe(true);
    expect(matches(t('x', 'A', { override: { en: { text: 'Grow faster' } } }), 'grow')).toBe(true);
    expect(matches(t('x', 'A'), 'nothing')).toBe(false);
  });
});

describe('isChanged', () => {
  it('is true with an edit in either language', () => {
    expect(isChanged(t('a', 'A'))).toBe(false);
    expect(isChanged(t('a', 'A', { override: { my: { text: 'x' } } }))).toBe(true);
  });
});

describe('groupByArea and areaSubtitle', () => {
  const items = [t('a', 'Home'), t('b', 'Errors', { override: { en: { text: 'x' } } }), t('c', 'Home')];
  it('groups in first-seen order', () => {
    expect(groupByArea(items).map((a) => [a.name, a.items.length])).toEqual([['Home', 2], ['Errors', 1]]);
  });
  it('is empty for nothing', () => expect(groupByArea([])).toEqual([]));
  it('writes the subtitle', () => {
    expect(areaSubtitle(items)).toBe('3 texts \u00b7 1 changed');
    expect(areaSubtitle([items[0]])).toBe('1 text \u00b7 0 changed');
  });
});

describe('saveLabel', () => {
  it('counts changes', () => {
    expect(saveLabel(0)).toBe('Save changes');
    expect(saveLabel(1)).toBe('Save 1 change');
    expect(saveLabel(3)).toBe('Save 3 changes');
  });
});

describe('pickArea', () => {
  const areas = [{ name: 'Home' }, { name: 'Errors' }];
  it('keeps the picked area when listed', () => expect(pickArea(areas, 'Errors').name).toBe('Errors'));
  it('falls back to the first', () => {
    expect(pickArea(areas, 'Gone').name).toBe('Home');
    expect(pickArea(areas, undefined).name).toBe('Home');
  });
  it('is undefined for no areas', () => expect(pickArea([], 'Home')).toBeUndefined());
});

describe('languagesText', () => {
  it('names languages', () => {
    expect(languagesText(['en'])).toBe('English');
    expect(languagesText(['en', 'my'])).toBe('English and Myanmar');
  });
});

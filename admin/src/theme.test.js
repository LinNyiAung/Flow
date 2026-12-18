import { describe, expect, it } from 'vitest';
import { THEME_KEY, applyTheme, readThemeChoice, resolveTheme } from './theme';

const storageWith = (value) => ({ getItem: (key) => (key === THEME_KEY ? value : null) });

describe('readThemeChoice', () => {
  it('returns the stored choice', () => {
    expect(readThemeChoice(storageWith('dark'))).toBe('dark');
    expect(readThemeChoice(storageWith('light'))).toBe('light');
    expect(readThemeChoice(storageWith('system'))).toBe('system');
  });

  it('falls back to system for a missing, unknown or unreadable value', () => {
    expect(readThemeChoice(storageWith(null))).toBe('system');
    expect(readThemeChoice(storageWith('purple'))).toBe('system');
    expect(readThemeChoice({ getItem: () => { throw new Error('blocked'); } })).toBe('system');
    expect(readThemeChoice(undefined)).toBe('system');
  });
});

describe('resolveTheme', () => {
  it('follows the device only for system', () => {
    expect(resolveTheme('system', true)).toBe('dark');
    expect(resolveTheme('system', false)).toBe('light');
    expect(resolveTheme('light', true)).toBe('light');
    expect(resolveTheme('dark', false)).toBe('dark');
  });
});

describe('applyTheme', () => {
  it('sets data-theme and color-scheme on the root', () => {
    const el = { dataset: {}, style: {} };
    applyTheme('dark', el);
    expect(el.dataset.theme).toBe('dark');
    expect(el.style.colorScheme).toBe('dark');
    applyTheme('light', el);
    expect(el.dataset.theme).toBe('light');
    expect(el.style.colorScheme).toBe('light');
  });
});

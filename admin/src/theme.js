import { useCallback, useEffect, useState } from 'react';

export const THEME_KEY = 'admin_theme';
export const THEME_CHOICES = ['system', 'light', 'dark'];

const DARK_QUERY = '(prefers-color-scheme: dark)';

/** The saved choice. Anything unknown, or a storage that throws (private mode), means "system". */
export const readThemeChoice = (storage) => {
  try {
    const value = storage?.getItem(THEME_KEY);
    return THEME_CHOICES.includes(value) ? value : 'system';
  } catch {
    return 'system';
  }
};

export const resolveTheme = (choice, prefersDark) => {
  if (choice === 'light' || choice === 'dark') return choice;
  return prefersDark ? 'dark' : 'light';
};

export const applyTheme = (theme, root = document.documentElement) => {
  root.dataset.theme = theme;
  root.style.colorScheme = theme;
};

const deviceQuery = () => (typeof window !== 'undefined' && window.matchMedia ? window.matchMedia(DARK_QUERY) : null);

const safeStorage = () => {
  try {
    return window.localStorage;
  } catch {
    return undefined;
  }
};

/** Reads the saved choice and puts the matching theme on the page. Call before the first render. */
export const applySavedTheme = () => {
  const mq = deviceQuery();
  applyTheme(resolveTheme(readThemeChoice(safeStorage()), Boolean(mq?.matches)));
};

/**
 * `choice` is what the person picked ('system' | 'light' | 'dark'), `theme` what is showing now. While the choice is
 * 'system' the theme follows the device and changes live when the device's setting does.
 */
export const useTheme = () => {
  const [choice, setChoiceState] = useState(() => readThemeChoice(safeStorage()));
  const [prefersDark, setPrefersDark] = useState(() => Boolean(deviceQuery()?.matches));

  useEffect(() => {
    const mq = deviceQuery();
    if (!mq) return undefined;
    const onChange = (e) => setPrefersDark(e.matches);
    mq.addEventListener('change', onChange);
    return () => mq.removeEventListener('change', onChange);
  }, []);

  const theme = resolveTheme(choice, prefersDark);

  useEffect(() => {
    applyTheme(theme);
  }, [theme]);

  const setChoice = useCallback((next) => {
    if (!THEME_CHOICES.includes(next)) return;
    try {
      safeStorage()?.setItem(THEME_KEY, next);
    } catch {
      // Not saved (storage blocked); the choice still applies until the page is reloaded.
    }
    setChoiceState(next);
  }, []);

  return { choice, setChoice, theme };
};

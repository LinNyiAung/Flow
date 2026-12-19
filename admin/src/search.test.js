import { describe, it, expect } from 'vitest';
import { matchPages, shortcutLabel, personSubtitle } from './search';

describe('personSubtitle', () => {
  const now = new Date('2026-12-19T05:00:00Z');
  it('says when they were last active', () => {
    expect(personSubtitle({ email: 'a@b.com', last_active: '2026-12-19T01:00:00Z' }, now)).toBe('a@b.com · active today');
    expect(personSubtitle({ email: 'a@b.com', last_active: '2026-12-18T04:00:00Z' }, now)).toBe('a@b.com · active yesterday');
    expect(personSubtitle({ email: 'a@b.com', last_active: '2026-12-03T04:00:00Z' }, now)).toBe('a@b.com · active 3 Dec');
  });
  it('keeps suspended, and copes with no activity', () => {
    expect(personSubtitle({ email: 'a@b.com', last_active: null, suspended: true }, now)).toBe('a@b.com · suspended');
    expect(personSubtitle({ email: 'a@b.com', last_active: '2026-12-03T04:00:00Z', suspended: true }, now)).toBe('a@b.com · active 3 Dec · suspended');
    expect(personSubtitle({ email: 'a@b.com' }, now)).toBe('a@b.com');
  });
});

describe('shortcutLabel', () => {
  it('writes ⌘ K on Apple devices and Ctrl K elsewhere', () => {
    expect(shortcutLabel('MacIntel')).toBe('⌘ K');
    expect(shortcutLabel('iPhone')).toBe('⌘ K');
    expect(shortcutLabel('Win32')).toBe('Ctrl K');
    expect(shortcutLabel()).toBe('Ctrl K');
  });
});

const pages = [
  { id: 'overview', label: 'Overview' },
  { id: 'users', label: 'Users' },
  { id: 'upgrade-requests', label: 'Upgrade requests' },
  { id: 'numbers', label: 'Numbers & times' },
  { id: 'ai', label: 'AI providers' },
  { id: 'ai-usage', label: 'AI usage & costs' },
  { id: 'logs', label: 'Activity log' },
];
const ids = (list) => list.map((p) => p.id);

describe('matchPages', () => {
  it('returns every page for an empty or blank query', () => {
    expect(matchPages('', pages)).toEqual(pages);
    expect(matchPages('   ', pages)).toEqual(pages);
    expect(matchPages(undefined, pages)).toEqual(pages);
  });

  it("finds both AI pages for 'ai', in nav order", () => {
    expect(ids(matchPages('ai', pages))).toEqual(['ai', 'ai-usage']);
  });

  it("finds 'Upgrade requests' for 'up req'", () => {
    expect(ids(matchPages('up req', pages))).toEqual(['upgrade-requests']);
  });

  it('is case-insensitive', () => {
    expect(ids(matchPages('USERS', pages))).toEqual(['users']);
    expect(ids(matchPages('Ai Prov', pages))).toEqual(['ai']);
  });

  it('matches the start of a word, not the middle', () => {
    expect(matchPages('sers', pages)).toEqual([]);
  });

  it('ignores punctuation such as the ampersand', () => {
    expect(ids(matchPages('numbers & times', pages))).toEqual(['numbers']);
  });

  it("returns nothing for 'xyz'", () => {
    expect(matchPages('xyz', pages)).toEqual([]);
  });

  it('keeps the order of the pages given', () => {
    expect(ids(matchPages('u', pages))).toEqual(['users', 'upgrade-requests', 'ai-usage']);
  });
});

describe('matchPages alias', () => {
  const withAlias = [{ id: 'users', label: 'Users' }, { id: 'settings', label: 'Settings', alias: 'Your account' }];
  it('finds a page by its alias as well as its label', () => {
    expect(matchPages('acc', withAlias).map((p) => p.id)).toEqual(['settings']);
    expect(matchPages('your acc', withAlias).map((p) => p.id)).toEqual(['settings']);
    expect(matchPages('sett', withAlias).map((p) => p.id)).toEqual(['settings']);
    expect(matchPages('use', withAlias).map((p) => p.id)).toEqual(['users']);
  });
});

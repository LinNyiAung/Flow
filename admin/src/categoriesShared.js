// Pure helpers for the Categories page.

// The icon keys the app understands (the same list the old select offered).
export const CATEGORY_ICON_KEYS = [
  'restaurant', 'home', 'bus', 'shopping_bag', 'movie', 'favorite', 'school', 'flight',
  'account_balance', 'work', 'trending_up', 'card_giftcard', 'replay', 'family', 'category',
];

/** "No subcategories", "1 subcategory", "4 subcategories". */
export const subCountLabel = (n) => {
  const count = Number(n) || 0;
  if (count === 0) return 'No subcategories';
  return `${count} subcategor${count === 1 ? 'y' : 'ies'}`;
};

/**
 * The icon keys to offer for a main category: the app's list, plus the category's own key when it is not on that
 * list, so saving a category with an unusual key never changes it.
 */
export const iconChoices = (current) => (
  current && !CATEGORY_ICON_KEYS.includes(current) ? [...CATEGORY_ICON_KEYS, current] : CATEGORY_ICON_KEYS
);

const matches = (cat, q) => (
  String(cat.name || '').toLowerCase().includes(q) || String(cat.name_my || '').toLowerCase().includes(q)
);

/** The main categories whose own name, Myanmar name or any subcategory's name contains `query` (all when empty). */
export const filterMains = (mains, query) => {
  const q = String(query || '').trim().toLowerCase();
  if (!q) return mains;
  return mains.filter((m) => matches(m, q) || (m.subs || []).some((s) => matches(s, q)));
};

/** Whether the edit panel's boxes differ from the saved category (`cat`), or from blank for a new one (cat = null). */
export const draftChanged = ({ name, nameMy, icon }, cat, isMain) => {
  if (!cat) return name.trim() !== '' || nameMy.trim() !== '' || (isMain && icon !== 'category');
  return name.trim() !== (cat.name ?? '')
    || nameMy.trim() !== (cat.name_my ?? '')
    || (isMain && icon !== (cat.icon ?? 'category'));
};

import { fmtRelativeDay } from './yangonTime';

const words = (text) => String(text ?? '').toLowerCase().split(/[^\p{L}\p{N}]+/u).filter(Boolean);

/** How the shortcut is written on this computer: ⌘ K on Apple devices, Ctrl K elsewhere. */
export const shortcutLabel = (platform = '') => (/mac|iphone|ipad/i.test(platform) ? '⌘ K' : 'Ctrl K');

/** "email · active today" / "email · active 3 Dec", with " · suspended" when suspended. `now` is for tests. */
export const personSubtitle = (user, now = new Date()) => {
  let active = '';
  if (user.last_active) {
    const day = fmtRelativeDay(user.last_active, now);
    if (day !== '—') active = `active ${/^(Today|Yesterday)$/.test(day) ? day.toLowerCase() : day}`;
  }
  return [user.email, active, user.suspended ? 'suspended' : ''].filter(Boolean).join(' · ');
};

/**
 * The pages whose label fits the query: every word typed has to be the start of a word in the label, so 'ai' finds
 * "AI providers" and "AI usage & costs", and 'up req' finds "Upgrade requests". Case does not matter. An empty query
 * gives all pages. The order of `pages` is kept.
 */
export const matchPages = (query, pages) => {
  const typed = words(query);
  if (typed.length === 0) return pages;
  return pages.filter((page) => {
    const label = words(`${page.label} ${page.alias ?? ''}`);
    return typed.every((t) => label.some((w) => w.startsWith(t)));
  });
};

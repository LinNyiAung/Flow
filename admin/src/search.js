const words = (text) => String(text ?? '').toLowerCase().split(/[^\p{L}\p{N}]+/u).filter(Boolean);

/** How the shortcut is written on this computer: ⌘ K on Apple devices, Ctrl K elsewhere. */
export const shortcutLabel = (platform = '') => (/mac|iphone|ipad/i.test(platform) ? '⌘ K' : 'Ctrl K');

/**
 * The pages whose label fits the query: every word typed has to be the start of a word in the label, so 'ai' finds
 * "AI providers" and "AI usage & costs", and 'up req' finds "Upgrade requests". Case does not matter. An empty query
 * gives all pages. The order of `pages` is kept.
 */
export const matchPages = (query, pages) => {
  const typed = words(query);
  if (typed.length === 0) return pages;
  return pages.filter((page) => {
    const label = words(page.label);
    return typed.every((t) => label.some((w) => w.startsWith(t)));
  });
};

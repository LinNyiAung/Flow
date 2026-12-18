const CATEGORY_LABELS = {
  bug: 'Bug',
  feature_request: 'Feature request',
  usability: 'Usability',
  general: 'General',
};

/** "Bug", "Feature request", "Usability", "General"; any other value reads as plain words with a capital first letter. */
export const categoryLabel = (category) => {
  const key = String(category ?? '');
  if (CATEGORY_LABELS[key]) return CATEGORY_LABELS[key];
  const words = key.replace(/_/g, ' ').trim();
  return words ? words.charAt(0).toUpperCase() + words.slice(1) : '';
};

/** The average rating as the design writes it ("4.3"), or "–" when there is none (nothing rated counts as none). */
export const fmtAverage = (value) => (typeof value === 'number' && Number.isFinite(value) && value > 0 ? value.toFixed(1) : '\u2013');

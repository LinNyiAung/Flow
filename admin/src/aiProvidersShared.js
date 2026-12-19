// Pure helpers for the AI providers page.

/** The features whose main provider is `providerId`. */
export const mainCount = (features, providerId) => (features || []).filter((f) => f.effective?.main?.provider === providerId);

/** "Main for 2 features", "Main for 1 feature", or a line saying it is the main for none. */
export const mainCountText = (mainFeatures) => {
  const n = mainFeatures.length;
  if (n === 0) return 'Not the main for any feature';
  return `Main for ${n} feature${n === 1 ? '' : 's'}`;
};

/** "Chat", "Chat and Voice", "Chat, Voice and Translation". */
export const joinNames = (names) => {
  if (names.length <= 1) return names.join('');
  return `${names.slice(0, -1).join(', ')} and ${names[names.length - 1]}`;
};

/**
 * One banner per provider whose state is "failing": { id, name, text }. The text only says what is known: which
 * features use the provider as their main one, and that their backups answer for them where they have any.
 */
export const failingBanners = (providers, statusById, features, labelOf) => (providers || [])
  .filter((p) => statusById?.[p.id]?.state === 'failing')
  .map((p) => {
    const used = mainCount(features, p.id).map((f) => f.label);
    return {
      id: p.id,
      name: labelOf(p.id),
      text: used.length === 0
        ? 'No feature uses it as its main provider.'
        : `${joinNames(used)} ${used.length === 1 ? 'uses' : 'use'} it as the main provider; their backups answer instead where they have any.`,
    };
  });

/** The backups a feature really uses: the default chain when it has no custom setting, else its own list. */
export const effectiveChain = (row) => {
  const own = row.effective?.backups;
  if (own == null) return { backups: row.default_chain || [], isDefault: true };
  return { backups: own, isDefault: false };
};

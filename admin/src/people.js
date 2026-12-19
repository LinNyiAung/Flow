// The letters in a person's round avatar. One rule for every page: the panel's people lists, person pages, admin
// avatars, the activity log and the tester chips all use these.

/**
 * Two letters, upper case: the first letters of the first two words ("Lin Nyi Aung" -> "LN"), or the first two letters
 * of a single word ("Su" -> "SU"). "?" for nothing.
 */
export const initials = (text) => {
  const words = String(text ?? '').trim().split(/\s+/).filter(Boolean);
  if (words.length === 0) return '?';
  const letters = words.length === 1
    ? Array.from(words[0]).slice(0, 2)
    : words.slice(0, 2).map((w) => Array.from(w)[0]);
  return letters.join('').toUpperCase();
};

/** The same, from the start of an email: "lin.nyi@x.com" -> "LN", "lin@x.com" -> "LI". Only the part before the @ counts. */
export const emailInitials = (email) =>
  initials(String(email ?? '').split('@')[0].split(/[^\p{L}\p{M}\p{N}]+/u).join(' '));

/** A person's letters from their name, or from their email when they have no name. */
export const personInitials = (name, email) => (String(name ?? '').trim() ? initials(name) : emailInitials(email));

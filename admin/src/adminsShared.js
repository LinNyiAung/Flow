// Pure helpers for the Admins page.

export const ROLE_LABELS = { super_admin: 'Super admin', admin: 'Admin', moderator: 'Moderator' };
export const ROLE_RANK = { super_admin: 3, admin: 2, moderator: 1 };
// The design's badge colours: moderator grey, admin blue, super admin green.
export const ROLE_TONE = { super_admin: 'jade', admin: 'blue', moderator: 'grey' };

export const roleLabel = (role) => ROLE_LABELS[role] || String(role || '');

/** "LN" for "Lin Nyi Aung", "S" for "Su", "?" for nothing: the first letters of the first two words, upper case. */
export const initials = (name) => {
  const words = String(name || '').trim().split(/\s+/).filter(Boolean);
  if (words.length === 0) return '?';
  return words.slice(0, 2).map((w) => Array.from(w)[0].toUpperCase()).join('');
};

/** "4 people can sign in to this panel" ("" for nobody). */
export const adminCountText = (n) => {
  if (!(n > 0)) return '';
  return `${n} ${n === 1 ? 'person can' : 'people can'} sign in to this panel`;
};

/** The first reason the add-admin form can't be sent yet, or null when it can. */
export const createFormProblem = (form) => {
  if (!form.name.trim() || !form.email.trim() || !form.password.trim()) return 'Please fill in all fields';
  if (form.password.length < 8) return 'Password must be at least 8 characters';
  return null;
};

/** Whether the add-admin form has anything typed (the role alone does not count: it always has a value). */
export const createFormDirty = (form) => !!(form.name || form.email || form.password);

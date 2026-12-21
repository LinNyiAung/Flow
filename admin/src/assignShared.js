// Pure helpers for assigning upgrade requests: the round avatar letters, the name line, the tabs and the menu.
import { initials as peopleInitials } from './people';
import { canWrite } from './api';

/** The letters in an assignee's round avatar ("Su Myat" -> "SM"); "?" for nobody. */
export const initials = (name) => peopleInitials(name);

/** "Su Myat" -> "Su". */
export const firstName = (name) => String(name ?? '').trim().split(/\s+/)[0] || '';

/** What a card says about who has it: the name, or "Not assigned". */
export const assigneeText = (assigned) => {
  const name = String(assigned?.name ?? '').trim();
  return name || 'Not assigned';
};

/** True when the row is assigned to the signed-in admin. */
export const isMine = (item, adminId) => !!adminId && item?.assigned_to?.id === adminId;

const isCount = (v) => typeof v === 'number' && Number.isFinite(v);

/**
 * The tabs above the list: [{ value, label, count }]. Mine is only for people who can write (moderators are never
 * assigned anything). `counts` is { pending, mine } from the server; a count that is not known yet is left undefined.
 */
export const requestTabs = (role, counts) => {
  const tabs = [{ value: 'pending', label: 'Pending', count: isCount(counts?.pending) ? counts.pending : undefined }];
  if (canWrite(role)) tabs.push({ value: 'mine', label: 'Mine', count: isCount(counts?.mine) ? counts.mine : undefined });
  tabs.push({ value: 'done', label: 'Done', count: undefined }, { value: 'dismissed', label: 'Dismissed', count: undefined });
  return tabs;
};

/** The choices in a card's menu: 'me' while it is not mine, 'pick' always, 'none' (unassign) while someone has it. */
export const assignMenu = (item, adminId) => {
  const choices = [];
  if (!isMine(item, adminId)) choices.push('me');
  choices.push('pick');
  if (item?.assigned_to) choices.push('none');
  return choices;
};

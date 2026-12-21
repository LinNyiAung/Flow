import { fmtDayMonth } from './yangonTime';

// Pure text helpers for Family books (the list, one family's page, and the line on a person's page).

const plural = (n, one, many) => `${n} ${n === 1 ? one : many}`;

/** "4 + 1 placeholder", "5", "2 · read-only", "3 + 2 placeholders · read-only". */
export const membersText = (row) => {
  const members = Number(row?.members) || 0;
  const placeholders = Number(row?.placeholders) || 0;
  let text = String(members);
  if (placeholders > 0) text += ` + ${plural(placeholders, 'placeholder', 'placeholders')}`;
  if (row?.read_only) text += ' · read-only';
  return text;
};

/** One member's line: what they can do, "Placeholder · no account", or "Left 3 Dec" for a former member. */
export const roleLine = (member) => {
  if (member?.status === 'former') return member.left_at ? `Left ${fmtDayMonth(member.left_at)}` : 'Left';
  if (member?.kind === 'placeholder') return 'Placeholder · no account';
  if (member?.role === 'owner') return 'Owner · their plan covers the family';
  if (member?.role === 'admin') return 'Admin · invites and manages members';
  return 'Member';
};

/** The short badge for a member: Owner, Admin, Member or Placeholder; '' for a former member. */
export const roleBadgeText = (member) => {
  if (member?.status === 'former') return '';
  if (member?.kind === 'placeholder') return 'Placeholder';
  if (member?.role === 'owner') return 'Owner';
  if (member?.role === 'admin') return 'Admin';
  return 'Member';
};

/** The list after a "Load more" page arrives: `prev` unchanged when the query changed meanwhile (`keyAtStart` is no longer the list's key), else the new rows added (duplicates dropped) and `hasMore` set from the page size. */
export const mergePage = (prev, keyAtStart, more, pageSize) => {
  if (prev.key !== keyAtStart) return prev;
  const seen = new Set((prev.items || []).map((x) => x.id));
  return { ...prev, items: [...(prev.items || []), ...more.filter((x) => !seen.has(x.id))], hasMore: more.length >= pageSize };
};

/** A person's family line: "3 members", "4 members, 1 placeholder". */
export const familyRefText = (f) => {
  const members = Number(f?.members) || 0;
  const placeholders = Number(f?.placeholders) || 0;
  return `${plural(members, 'member', 'members')}${placeholders > 0 ? `, ${plural(placeholders, 'placeholder', 'placeholders')}` : ''}`;
};

const KINDS = [['entry', 'entry', 'entries'], ['move', 'move', 'moves'], ['goal', 'goal', 'goals'], ['budget', 'budget', 'budgets']];

/** "7 in the last 30 days: 5 entries, 1 goal, 1 budget", or "Nothing deleted in the last 30 days". Kinds with 0 are left out. */
export const deletionsText = (d) => {
  const total = Number(d?.total) || 0;
  const days = Number(d?.days) || 30;
  if (total === 0) return `Nothing deleted in the last ${days} days`;
  const parts = KINDS
    .map(([key, one, many]) => [Number(d?.by_type?.[key]) || 0, one, many])
    .filter(([n]) => n > 0)
    .map(([n, one, many]) => plural(n, one, many));
  return `${total} in the last ${days} days: ${parts.join(', ')}`;
};

/** "Waiting · expires 28 Dec", "Expired 10 Dec", "Accepted", "Declined", "Cancelled". */
export const inviteStatusText = (inv) => {
  switch (inv?.status) {
    case 'pending': return `Waiting · expires ${fmtDayMonth(inv.expires_at)}`;
    case 'expired': return `Expired ${fmtDayMonth(inv.expires_at)}`;
    case 'accepted': return 'Accepted';
    case 'declined': return 'Declined';
    case 'cancelled': return 'Cancelled';
    default: return String(inv?.status ?? '');
  }
};

/** The average family size to one decimal: "2.8". */
export const averageText = (n) => (Number(n) || 0).toFixed(1);

/** The role on a person's page, in words: "Owner", "Admin", "Member". */
export const roleWord = (role) => (role === 'owner' ? 'Owner' : role === 'admin' ? 'Admin' : 'Member');

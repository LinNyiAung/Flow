// Each audience: its count key, the key counting those with a push-capable device, and how it reads in a sentence.
export const BROADCAST_TARGETS = [
  { value: 'all', label: 'All Users', statKey: 'total_users', pushKey: 'users_with_push_enabled', sentence: 'all users' },
  { value: 'free', label: 'Free Users', statKey: 'free_users', pushKey: 'free_with_push', sentence: 'all free users' },
  { value: 'plus', label: 'Plus Users', statKey: 'plus_users', pushKey: 'plus_with_push', sentence: 'all Plus users' },
  { value: 'pro', label: 'Pro Users', statKey: 'pro_users', pushKey: 'pro_with_push', sentence: 'all Pro users' },
  { value: 'paid', label: 'Paid Users', statKey: 'paid_users', pushKey: 'paid_with_push', sentence: 'all paid users (Plus and Pro)' },
];

export const BROADCAST_TYPES = [
  { value: 'system_broadcast', label: 'System Broadcast' },
  { value: 'admin_announcement', label: 'Admin Announcement' },
];

export const fmtNum = (v) => (Number(v) || 0).toLocaleString();

export const targetLabel = (value) => BROADCAST_TARGETS.find((t) => t.value === value)?.label ?? value;
export const typeLabel = (value) => BROADCAST_TYPES.find((t) => t.value === value)?.label ?? value;

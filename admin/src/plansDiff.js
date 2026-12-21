import { PLANS, planLabel, featureLabel, FAMILY_MEMBERS_LABEL, FAMILY_PLACEHOLDERS_LABEL } from './planLabels';

// The owner's contact fields, as the API names them (owner_contact).
export const OWNER_KEYS = ['email', 'viber', 'telegram', 'facebook', 'messenger'];
export const MODE_LABELS = { locked: 'Locked', included: 'Included', counted: 'Counted' };
export const PERIOD_LABELS = { week: 'per week', month: 'per month' };

const OWNER_LABELS = { email: 'Email', viber: 'Viber number', telegram: 'Telegram', facebook: 'Facebook page', messenger: 'Messenger' };

// A limit as the cells show it: Locked, Included, or "5 per week" (a stale quota under Locked/Included is not shown).
const limitText = (lim) => {
  if (lim.mode === 'counted') return `${lim.quota === '' ? '—' : lim.quota} ${PERIOD_LABELS[lim.period] ?? lim.period}`;
  return MODE_LABELS[lim.mode] ?? lim.mode;
};

/**
 * The words for the "N unsaved changes" bar: up to three names like "Pro chat" or "Plus yearly price", then
 * "and N more". Contact and owner edits read "Contact: English". Empty for no changes.
 */
export const changesSummary = (changes) => {
  if (changes.length === 0) return '';
  const names = changes.map((c) => {
    const label = c.label.replace(/ \(MMK\)$/, '');
    return PLANS.map(planLabel).includes(c.group) ? `${c.group} ${label.charAt(0).toLowerCase()}${label.slice(1)}` : `${c.group}: ${label}`;
  });
  const shown = names.slice(0, 3).join(', ');
  const more = names.length > 3 ? ` and ${names.length - 3} more` : '';
  return `${changes.length} unsaved ${changes.length === 1 ? 'change' : 'changes'}: ${shown}${more}`;
};

/** The line under a plan's name in the Limits header: "Free", "5,000 Ks a month", or "No price set". */
export const planPriceLine = (plan, monthly) => {
  if (plan === 'free') return 'Free';
  if (!/^\d+$/.test(monthly ?? '') || Number(monthly) < 1) return 'No price set';
  return `${Number(monthly).toLocaleString('en-US')} Ks a month`;
};

/**
 * What differs between two drafts, field by field, as the form holds them (so "5000" vs "5000" is no change; an empty
 * price or contact shows as "—"). Plans first (limits, cost cap, prices, family limits), then contact text, then owner.
 */
export const planChanges = (before, after, features) => {
  const out = [];
  // `key` is the server's change key for a per-plan field ("pro.price_monthly_mmk", "pro.limits.chat"); contact and owner edits have none.
  const push = (group, label, from, to, key) => {
    if (from !== to) out.push({ group, label, from: from === '' ? '—' : from, to: to === '' ? '—' : to, ...(key ? { key } : {}) });
  };
  for (const plan of PLANS) {
    const a = before.plans[plan];
    const b = after.plans[plan];
    const group = planLabel(plan);
    for (const feature of features) {
      if (a.limits[feature] && b.limits[feature]) {
        push(group, featureLabel(feature), limitText(a.limits[feature]), limitText(b.limits[feature]), `${plan}.limits.${feature}`);
      }
    }
    push(group, 'Monthly cost cap', `$${a.cost}`, `$${b.cost}`, `${plan}.cost_cap_usd`);
    if (plan !== 'free') {
      push(group, 'Monthly price (MMK)', a.monthly, b.monthly, `${plan}.price_monthly_mmk`);
      push(group, 'Yearly price (MMK)', a.yearly, b.yearly, `${plan}.price_yearly_mmk`);
    }
    push(group, FAMILY_MEMBERS_LABEL, a.famMembers, b.famMembers, `${plan}.family_max_members`);
    push(group, FAMILY_PLACEHOLDERS_LABEL, a.famPlaceholders, b.famPlaceholders, `${plan}.family_max_placeholders`);
  }
  push('Contact', 'English', before.contact.en, after.contact.en);
  push('Contact', 'Myanmar', before.contact.my, after.contact.my);
  for (const key of OWNER_KEYS) {
    push('Owner', OWNER_LABELS[key], before.owner[key].trim(), after.owner[key].trim());
  }
  return out;
};

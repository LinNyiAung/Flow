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
 * What differs between two drafts, field by field, as the form holds them (so "5000" vs "5000" is no change; an empty
 * price or contact shows as "—"). Plans first (limits, cost cap, prices, family limits), then contact text, then owner.
 */
export const planChanges = (before, after, features) => {
  const out = [];
  const push = (group, label, from, to) => {
    if (from !== to) out.push({ group, label, from: from === '' ? '—' : from, to: to === '' ? '—' : to });
  };
  for (const plan of PLANS) {
    const a = before.plans[plan];
    const b = after.plans[plan];
    const group = planLabel(plan);
    for (const feature of features) {
      if (a.limits[feature] && b.limits[feature]) {
        push(group, featureLabel(feature), limitText(a.limits[feature]), limitText(b.limits[feature]));
      }
    }
    push(group, 'Monthly cost cap', `$${a.cost}`, `$${b.cost}`);
    if (plan !== 'free') {
      push(group, 'Monthly price (MMK)', a.monthly, b.monthly);
      push(group, 'Yearly price (MMK)', a.yearly, b.yearly);
    }
    push(group, FAMILY_MEMBERS_LABEL, a.famMembers, b.famMembers);
    push(group, FAMILY_PLACEHOLDERS_LABEL, a.famPlaceholders, b.famPlaceholders);
  }
  push('Contact', 'English', before.contact.en, after.contact.en);
  push('Contact', 'Myanmar', before.contact.my, after.contact.my);
  for (const key of OWNER_KEYS) {
    push('Owner', OWNER_LABELS[key], before.owner[key].trim(), after.owner[key].trim());
  }
  return out;
};

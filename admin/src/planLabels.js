// Plan and feature names shared by the Plans page and the per-user usage panel.
// Keys match the backend catalogue (backend/plans/catalog.py).

export const PLANS = ['free', 'plus', 'pro'];
export const MODES = ['locked', 'included', 'counted'];
export const PERIODS = ['week', 'month'];

export const PLAN_LABELS = { free: 'Free', plus: 'Plus', pro: 'Pro' };

export const FEATURES = [
  'chat', 'chat_advanced', 'insight_monthly', 'insight_weekly', 'insight_translation',
  'insight_custom', 'entry', 'budget_suggestion', 'reports',
];

export const FEATURE_LABELS = {
  chat: 'Chat',
  chat_advanced: 'Advanced chat',
  insight_monthly: 'Monthly insight',
  insight_weekly: 'Weekly insight',
  insight_translation: 'Insight translation',
  insight_custom: 'Custom insight',
  entry: 'AI entries',
  budget_suggestion: 'Budget suggestions',
  reports: 'Reports',
};

// Badge colours per plan, shared by the users list and the upgrade requests list: Free blue, Plus gold, Pro jade.
// PLAN_TONE is for the kit Badge; PLAN_BADGE is the same pair as classes for the places that draw their own badge.
export const PLAN_TONE = { free: 'blue', plus: 'gold', pro: 'jade' };
export const PLAN_BADGE = {
  free: 'bg-blue-container border-transparent text-blue',
  plus: 'bg-gold-container border-transparent text-gold',
  pro: 'bg-jade-container border-transparent text-jade',
};

// The family limit fields on the Plans page.
export const FAMILY_MEMBERS_LABEL = 'Family members (max)';
export const FAMILY_PLACEHOLDERS_LABEL = 'Placeholders (max)';

export const planLabel = (plan) => PLAN_LABELS[plan] ?? String(plan);
export const featureLabel = (feature) => FEATURE_LABELS[feature] ?? String(feature);

// Saved groups: the rule table, the sentence a rule list reads as, and the checks the editor makes before it saves.
// Pure functions only. The server (backend/saved_groups.py) checks everything again; these keep the editor honest.
import { dayKey, fmtRelativeDay } from './yangonTime';
import { FEATURES, FEATURE_LABELS, PLAN_LABELS } from './planLabels';

export const MAX_RULES = 10;
export const NAME_MAX = 60;

const op = (value, label) => ({ op: value, label });

const PLAN_CHOICES = ['free', 'trial', 'plus', 'pro', 'paid'].map((value) => ({
  value, label: value === 'trial' ? 'Trial' : value === 'paid' ? 'Paid' : PLAN_LABELS[value],
}));
const LANGUAGE_CHOICES = [{ value: 'en', label: 'English' }, { value: 'my', label: 'Myanmar' }];
const FEATURE_CHOICES = [{ value: 'any', label: 'Any limit' }, ...FEATURES.map((value) => ({ value, label: FEATURE_LABELS[value] }))];

/**
 * The fields a rule can test, in the order the editor lists them. `kind` says what the value is:
 * 'choice' (one of `options`), 'days' / 'count' (a whole number from `min` to `max`), 'tag', 'currency', 'feature'
 * (`options`, "any" first) or 'none'. A test that takes no value (`never`) is listed in `noValue`.
 */
export const FIELD_DEFS = {
  plan: { label: 'Plan', kind: 'choice', options: PLAN_CHOICES, ops: [op('is', 'is'), op('is_not', 'is not')] },
  plan_ends: { label: 'Plan ends', kind: 'days', min: 1, max: 90, start: 7, ops: [op('within_days', 'within')] },
  joined: { label: 'Joined', kind: 'days', min: 1, max: 3650, start: 30, ops: [op('within_days', 'within'), op('more_than_days', 'more than')] },
  last_active: {
    label: 'Last active', kind: 'days', min: 1, max: 3650, start: 30, noValue: ['never'],
    ops: [op('within_days', 'within'), op('more_than_days', 'more than'), op('never', 'never')],
  },
  language: { label: 'Language', kind: 'choice', options: LANGUAGE_CHOICES, ops: [op('is', 'is')] },
  currency: { label: 'Currency', kind: 'currency', ops: [op('is', 'is')] },
  tag: { label: 'Tag', kind: 'tag', ops: [op('has', 'has'), op('has_not', "doesn't have")] },
  family: { label: 'Family book', kind: 'none', ops: [op('in_one', 'is in one'), op('in_none', 'is in none')] },
  hit_limit: { label: 'Hit a limit', kind: 'feature', options: FEATURE_CHOICES, ops: [op('this_period', 'this week or month')] },
  entries: { label: 'Entries', kind: 'count', min: 0, max: 1000000, start: 10, ops: [op('at_least', 'at least'), op('fewer_than', 'fewer than')] },
};

export const FIELD_ORDER = Object.keys(FIELD_DEFS);

/** The kind of value a rule takes ('none' for a test with no value, like Last active never). */
export const valueKind = (rule) => {
  const def = FIELD_DEFS[rule?.field];
  if (!def) return 'none';
  return def.noValue?.includes(rule.op) ? 'none' : def.kind;
};

const firstValue = (def) => {
  if (def.kind === 'choice' || def.kind === 'feature') return def.options[0].value;
  if (def.kind === 'days' || def.kind === 'count') return def.start;
  if (def.kind === 'none') return null;
  return '';   // tag, currency: the admin picks one
};

/** A new rule for `field`: its first test and a starting value (a tag or currency starts empty and must be picked). */
export const ruleForField = (field) => {
  const def = FIELD_DEFS[field];
  return { field, op: def.ops[0].op, value: firstValue(def) };
};

/** The rule a new row starts with. */
export const blankRule = () => ruleForField('plan');

/** The rule with its test changed: Last active never drops the number, any other test keeps or restores a value. */
export const ruleWithOp = (rule, nextOp) => {
  const next = { ...rule, op: nextOp };
  const def = FIELD_DEFS[rule.field];
  if (def.noValue?.includes(nextOp)) next.value = null;
  else if (next.value === null || next.value === undefined) next.value = firstValue(def);
  return next;
};

/** The editor's draft for a group, or a blank one for a new group. The rules are copied. */
export const draftFromGroup = (group) => ({
  name: group?.name ?? '',
  rules: group?.rules?.length ? group.rules.map((r) => ({ ...r })) : [blankRule()],
});

const num = (n) => (n >= 10000 ? n.toLocaleString('en-US') : String(n));
const days = (n) => (Number(n) === 1 ? '1 day' : `${Number(n).toLocaleString('en-US')} days`);

const phrase = (rule, tagNames) => {
  const { field, value } = rule;
  switch (field) {
    case 'plan': return `plan is ${rule.op === 'is_not' ? 'not ' : ''}${PLAN_CHOICES.find((c) => c.value === value)?.label ?? value}`;
    case 'plan_ends': return `ends within ${days(value)}`;
    case 'joined':
    case 'last_active': {
      const name = field === 'joined' ? 'joined' : 'last active';
      if (rule.op === 'never') return 'never active';
      return rule.op === 'within_days' ? `${name} within ${days(value)}` : `${name} more than ${days(value)} ago`;
    }
    case 'language': return `language is ${LANGUAGE_CHOICES.find((c) => c.value === value)?.label ?? value}`;
    case 'currency': return `currency is ${String(value).toUpperCase()}`;
    case 'tag': return `tag is ${rule.op === 'has_not' ? 'not ' : ''}${tagNames?.[value] || 'Deleted tag'}`;
    case 'family': return rule.op === 'in_one' ? 'in a family' : 'not in a family';
    case 'hit_limit': return value === 'any' ? 'hit any limit this period' : `hit ${(FEATURE_LABELS[value] ?? String(value).replace(/_/g, ' ')).toLowerCase()} limit this period`;
    case 'entries': return rule.op === 'at_least' ? `has ${Number(value).toLocaleString('en-US')}+ entries` : `has fewer than ${Number(value).toLocaleString('en-US')} entries`;
    default: return `${field} ${rule.op} ${value}`;
  }
};

/**
 * The rules as one line: "Plan is Plus · ends within 7 days". `tagNames` is { tag id: name }; a tag that is not in it
 * reads "Deleted tag" (it was deleted after the group was saved).
 */
export const ruleText = (rules, tagNames = {}) => {
  const text = (rules ?? []).map((r) => phrase(r, tagNames)).join(' · ');
  return text.charAt(0).toUpperCase() + text.slice(1);
};

/**
 * A line under a rule that needs more than its words. The plan end is a bound that stays open: a plan counts when it ends
 * after now and before the end of the last day (Yangon), so "within 7 days" means before the end of day 7 from today.
 */
export const ruleHint = (rule) => {
  if (rule?.field === 'plan_ends' && Number.isFinite(Number(rule.value)) && Number(rule.value) > 0) {
    return `Plans that end after now and before the end of day ${Number(rule.value)} from today (Yangon time).`;
  }
  return '';
};

/** "23 people match", "1 person matches", "Nobody matches". */
export const matchText = (n) => {
  const count = Number(n) || 0;
  if (count === 0) return 'Nobody matches';
  return count === 1 ? '1 person matches' : `${count.toLocaleString('en-US')} people match`;
};

/** Who a broadcast to the group would reach now: "18 people, 16 with a phone notification. Suspended people are left out." */
export const audienceText = ({ count, with_push: withPush } = {}) => {
  const n = Number(count) || 0;
  const left = 'Suspended people are left out.';
  if (n === 0) return `Nobody. ${left}`;
  return `${n === 1 ? '1 person' : `${n.toLocaleString('en-US')} people`}, ${Number(withPush) || 0} with a phone notification. ${left}`;
};

const dayNumber = (key) => {
  const [y, m, d] = key.split('-').map(Number);
  return Date.UTC(y, m - 1, d) / 86400000;
};

/** "Never used", "Used today", "Used yesterday", "Used 2 days ago" (up to 6), then "Used 9 Dec". Days are Yangon days. */
export const lastUsedText = (iso, now = new Date()) => {
  const used = dayKey(iso);
  if (!used) return 'Never used';
  const nowDate = now instanceof Date ? now : new Date(now);
  const diff = dayNumber(dayKey(nowDate)) - dayNumber(used);
  if (diff <= 0) return 'Used today';
  if (diff === 1) return 'Used yesterday';
  if (diff <= 6) return `Used ${diff} days ago`;
  return `Used ${fmtRelativeDay(iso, nowDate)}`;
};

/** The editor's and the delete box's note about broadcasts already scheduled with the group ('' for none). */
export const scheduledNote = (n) => {
  const count = Number(n) || 0;
  if (count <= 0) return '';
  return count === 1
    ? '1 scheduled broadcast uses this group; it keeps the rules it was scheduled with.'
    : `${count} scheduled broadcasts use this group; they keep the rules they were scheduled with.`;
};

const isWhole = (v) => v !== '' && v !== null && v !== undefined && Number.isInteger(Number(v));

/** What is wrong with one rule (a sentence), or ''. */
const ruleProblem = (rule, n) => {
  const def = FIELD_DEFS[rule?.field];
  if (!def || !def.ops.some((o) => o.op === rule.op)) return `Rule ${n}: choose a field and a test.`;
  const kind = valueKind(rule);
  if (kind === 'days' || kind === 'count') {
    const v = Number(rule.value);
    if (!isWhole(rule.value) || v < def.min || v > def.max) return `Rule ${n}: enter a whole number from ${num(def.min)} to ${num(def.max)}.`;
  } else if (kind === 'choice' || kind === 'feature') {
    if (!def.options.some((o) => o.value === rule.value)) return `Rule ${n}: choose a value.`;
  } else if (kind === 'tag') {
    if (!rule.value) return `Rule ${n}: pick a tag.`;
  } else if (kind === 'currency') {
    if (!rule.value) return `Rule ${n}: pick a currency.`;
  }
  return '';
};

/** What is wrong with a list of rules as plain sentences ([] when the server can be asked who matches). */
export const rulesProblems = (rules) => {
  const list = rules ?? [];
  if (list.length === 0) return ['Add at least one rule.'];
  if (list.length > MAX_RULES) return [`A group has at most ${MAX_RULES} rules.`];
  return list.map((rule, i) => ruleProblem(rule, i + 1)).filter(Boolean);
};

/** Everything wrong with a draft ({ name, rules }) as plain sentences, in the order the editor shows them. [] when it can be saved. */
export const draftProblems = (draft) => {
  const problems = [];
  const name = String(draft?.name ?? '').trim();
  if (!name) problems.push('Give the group a name.');
  else if (name.length > NAME_MAX) problems.push(`The name is ${NAME_MAX} characters at most.`);
  return [...problems, ...rulesProblems(draft?.rules)];
};

/** The rules as the server takes them: numbers as numbers, no value for a test that has none. */
export const buildRules = (rules) => (rules ?? []).map((rule) => {
  const kind = valueKind(rule);
  const value = kind === 'none' ? null : (kind === 'days' || kind === 'count') ? Number(rule.value) : rule.value;
  return { field: rule.field, op: rule.op, value };
});

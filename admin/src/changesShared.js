// Pure helpers for the Changes card on Plans and App control, and for the base of a save. The server (Task 6) sends each
// change as { id, area, kind, items: [{ key, before, after }], summary, admin_name, admin_email, created_at, undoes_id,
// undone_by, can_undo }. Keys: "<plan>.limits.<feature>", "<plan>.cost_cap_usd", "<plan>.price_monthly_mmk" and
// "<plan>.price_yearly_mmk", "<plan>.family_max_members" and "<plan>.family_max_placeholders", "upgrade_contact.en|my",
// "owner_contact.<field>"; "switches.<key>.paused|message_en|message_my", "maintenance.on|message_en|message_my|back_by|
// testers"; "announcement:<id>". All times show on the Yangon calendar.
import { PLANS, planLabel, featureLabel, FAMILY_MEMBERS_LABEL, FAMILY_PLACEHOLDERS_LABEL } from './planLabels';
import { fmtDay, fmtDayMonth } from './yangonTime';
import { actionErrorMessage } from './refusals';

export const UNDO_SECONDS = 10;
const TEXT_CUT = 25;   // announcement text shown in a line, then an ellipsis

const OWNER_LABELS = { email: 'Email', viber: 'Viber number', telegram: 'Telegram', facebook: 'Facebook page', messenger: 'Messenger' };

const ks = (n) => `${Number(n).toLocaleString('en-US')} Ks`;
const capital = (s) => (s ? s.charAt(0).toUpperCase() + s.slice(1) : s);
const lower = (s) => (s ? s.charAt(0).toLowerCase() + s.slice(1) : s);
const humanize = (key) => capital(String(key).replace(/_/g, ' '));
const period = (p) => (p === 'week' ? 'a week' : 'a month');

const switchNameOf = (key, ctx) => (ctx && typeof ctx.switchName === 'function' && ctx.switchName(key)) || humanize(key);

/** One limit as the Plans cells show it: "Locked", "Included" or "500 a month"; "not set" when there is none. */
const limitText = (lim) => {
  if (!lim || typeof lim !== 'object') return 'not set';
  if (lim.mode === 'counted') return `${lim.quota} ${period(lim.period)}`;
  if (lim.mode === 'locked') return 'Locked';
  if (lim.mode === 'included') return 'Included';
  return 'not set';
};

const limitChange = (before, after) => {
  if (before?.mode === 'counted' && after?.mode === 'counted' && before.period === after.period) {
    return `${before.quota} \u2192 ${after.quota} ${period(after.period)}`;
  }
  return `${limitText(before)} \u2192 ${limitText(after)}`;
};

const priceChange = (before, after) => {
  if (typeof before === 'number' && typeof after === 'number') return `${Number(before).toLocaleString('en-US')} \u2192 ${ks(after)}`;
  return `${before == null ? 'not set' : ks(before)} \u2192 ${after == null ? 'not set' : ks(after)}`;
};

const cut = (text) => {
  const t = String(text ?? '').trim();
  if (!t) return '(no text)';
  return t.length > TEXT_CUT ? `${t.slice(0, TEXT_CUT)}\u2026` : t;
};

/** The plan part of a key and what is after it, or null when the key does not start with a plan. */
const planKey = (key) => {
  const [plan, ...rest] = String(key).split('.');
  return PLANS.includes(plan) ? { plan, field: rest[0], feature: rest[1] } : null;
};

/** One line for one item; null when an item has nothing to say (a message already covered by another item). */
const lineFor = (item, ctx) => {
  const { key, before, after } = item;
  const pk = planKey(key);
  if (pk) {
    const head = planLabel(pk.plan);
    if (pk.field === 'limits') return `${head} \u00b7 ${featureLabel(pk.feature)} ${limitChange(before, after)}`;
    if (pk.field === 'cost_cap_usd') return `${head} \u00b7 Cost cap $${before} \u2192 $${after}`;
    if (pk.field === 'price_monthly_mmk' || pk.field === 'price_yearly_mmk') {
      const label = pk.field === 'price_monthly_mmk' ? 'Monthly price' : 'Yearly price';
      return `${head} \u00b7 ${label} ${priceChange(before, after)}`;
    }
    if (pk.field === 'family_max_members') return `${head} \u00b7 ${FAMILY_MEMBERS_LABEL.replace(' (max)', '')} ${before} \u2192 ${after}`;
    if (pk.field === 'family_max_placeholders') return `${head} \u00b7 ${FAMILY_PLACEHOLDERS_LABEL.replace(' (max)', '')} ${before} \u2192 ${after}`;
  }
  if (key === 'upgrade_contact.en') return 'Contact \u00b7 English changed';
  if (key === 'upgrade_contact.my') return 'Contact \u00b7 Myanmar changed';
  if (key.startsWith('owner_contact.')) {
    const f = key.slice('owner_contact.'.length);
    return `Your contact \u00b7 ${OWNER_LABELS[f] ?? humanize(f)} changed`;
  }
  const sw = /^switches\.([^.]+)\.(paused|message_en|message_my)$/.exec(key);
  if (sw) {
    const name = switchNameOf(sw[1], ctx);
    if (sw[2] === 'paused') return after ? `${name} switched off for everyone` : `${name} switched back on`;
    return `${name} message changed`;
  }
  if (key === 'maintenance.on') return after ? 'Maintenance turned on' : 'Maintenance turned off';
  if (key === 'maintenance.message_en' || key === 'maintenance.message_my') return 'Maintenance message changed';
  if (key === 'maintenance.back_by') return 'Maintenance back-by time changed';
  if (key === 'maintenance.testers') return 'Testers changed';
  if (key.startsWith('announcement:')) {
    const text = cut((after ?? before)?.text_en);
    const verb = before == null ? 'created' : after == null ? 'deleted' : 'edited';
    return `Announcement \u201c${text}\u201d ${verb}`;
  }
  return `Changed ${key}`;
};

/**
 * The lines of one change, one per field, in plain English ("Pro \u00b7 Chat 500 \u2192 600 a month", "Voice switched back on").
 * `ctx`: { switchName(key) -> the name on the App control page }. A message in both
 * languages is one line.
 */
export const changeLines = (change, ctx = {}) => {
  const out = [];
  for (const item of change?.items ?? []) {
    const line = lineFor(item, ctx);
    if (line && !out.includes(line)) out.push(line);
  }
  return out;
};

/** "Undone by Lin, 2 Dec". */
export const undoneText = (undoneBy) => `Undone by ${undoneBy?.admin_name || 'someone'}, ${fmtDayMonth(undoneBy?.created_at)}`;

/** Who made a change: the name, else the email (the server masks it for a moderator). */
export const whoText = (change) => change?.admin_name || change?.admin_email || 'Someone';

/** The line under the list: where older changes are. `historyStart` is the first change of the area (ISO) or null. */
export const historyNote = (historyStart) => (historyStart
  ? `Changes before ${fmtDay(historyStart)} are in the Activity log.`
  : 'Changes made before this list began are in the Activity log.');

// ─── Names of fields, for a refused Undo ──────────────────────────────────────
const fieldName = (key, ctx) => {
  const pk = planKey(key);
  if (pk) {
    const head = planLabel(pk.plan);
    if (pk.field === 'limits') return `${head} ${lower(featureLabel(pk.feature))}`;
    if (pk.field === 'cost_cap_usd') return `${head} cost cap`;
    if (pk.field === 'price_monthly_mmk') return `${head} monthly price`;
    if (pk.field === 'price_yearly_mmk') return `${head} yearly price`;
    if (pk.field === 'family_max_members') return `${head} family members`;
    if (pk.field === 'family_max_placeholders') return `${head} placeholders`;
  }
  if (key === 'upgrade_contact.en') return 'The English upgrade contact';
  if (key === 'upgrade_contact.my') return 'The Myanmar upgrade contact';
  if (key.startsWith('owner_contact.')) return `Your ${lower(OWNER_LABELS[key.slice(14)] ?? humanize(key.slice(14)))}`;
  const sw = /^switches\.([^.]+)\.(paused|message_en|message_my)$/.exec(key);
  if (sw) return sw[2] === 'paused' ? switchNameOf(sw[1], ctx) : `${switchNameOf(sw[1], ctx)} message`;
  if (key === 'maintenance.on') return 'Maintenance';
  if (key === 'maintenance.message_en' || key === 'maintenance.message_my') return 'The maintenance message';
  if (key === 'maintenance.back_by') return 'The back-by time';
  if (key === 'maintenance.testers') return 'The tester list';
  if (key.startsWith('announcement:')) return 'The announcement';
  return key;
};

/** What a field holds now, for the plain-English sentence; null when it is not worth saying (texts, lists). */
const nowText = (key, value) => {
  if (value === undefined) return null;
  const pk = planKey(key);
  if (pk) {
    if (pk.field === 'limits') return value ? limitText(value) : null;
    if (pk.field === 'cost_cap_usd') return value == null ? null : `$${value}`;
    if (pk.field === 'price_monthly_mmk' || pk.field === 'price_yearly_mmk') {
      return value == null ? 'not set' : ks(value);
    }
    if (pk.field === 'family_max_members' || pk.field === 'family_max_placeholders') return value == null ? null : String(value);
  }
  if (/^switches\.[^.]+\.paused$/.test(key)) return value ? 'switched off' : 'switched on';
  if (key === 'maintenance.on') return value ? 'on' : 'off';
  return null;
};

/**
 * The server's 409 `fields` for a refused Undo as plain sentences, one per field: "Pro chat was changed again on 3 Dec
 * by Su Myat. Change it by hand." (with "(now 600 a month)" when the field's value is known). '' for no fields.
 */
export const changedSinceText = (fields, ctx = {}) => (fields ?? []).map((f) => {
  const when = f.changed_at ? ` on ${fmtDayMonth(f.changed_at)}` : '';
  const who = f.changed_by ? ` by ${f.changed_by}` : '';
  const now = nowText(f.key, f.now);
  return `${fieldName(f.key, ctx)} was changed again${when}${who}${now ? ` (now ${now})` : ''}. Change it by hand.`;
}).join(' ');

/** The server's own message for a save refused because the page is out of date (409 changed_since); null otherwise. */
export const changedSinceSave = (err) => {
  const detail = err && typeof err === 'object' ? err.detail : null;
  if (err?.status === 409 && detail && typeof detail === 'object' && detail.code === 'changed_since'
    && typeof detail.message === 'string' && detail.message) return detail.message;
  return null;
};

/** What to show for a failed Undo: the changed fields when the server lists them, else the refusal sentence. */
export const undoErrorText = (err, ctx = {}) => {
  const detail = err && typeof err === 'object' ? err.detail : null;
  if (detail && typeof detail === 'object' && detail.code === 'changed_since' && Array.isArray(detail.fields) && detail.fields.length) {
    return changedSinceText(detail.fields, ctx);
  }
  return actionErrorMessage(err, 'Could not undo the change.');
};

// ─── The base of a save ───────────────────────────────────────────────────────
/** `body` with base_change_id set, null when there is none: an explicit null is checked, a missing key is not. */
export const withBase = (body, base) => ({ ...body, base_change_id: base ?? null });

/** The base a page keeps: the head_change_id of the same answer that carries the values on screen (a GET or a PUT). */
export const baseOf = (answer) => answer?.head_change_id ?? null;

/** Whether change items (each with the server's `key`) include a plan price. Decided by key, never by a label. */
export const touchesPrice = (items) => (items ?? []).some((it) => /\.price_(monthly|yearly)_mmk$/.test(it?.key ?? ''));

/** Whether this role can undo a change with these items: a price needs a super admin (as the server decides), anything else an admin up. */
export const mayOfferUndo = (items, role) => (touchesPrice(items) ? role === 'super_admin' : role === 'admin' || role === 'super_admin');

/** When the Undo button on a "Saved" toast stops (ms). */
export const undoUntil = (now = Date.now()) => now + UNDO_SECONDS * 1000;

/** `more` appended to `list`, skipping rows already there (a reload between pages can repeat one). */
export const mergePage = (list, more) => [...list, ...more.filter((r) => !list.some((x) => x.id === r.id))];

import { csvFallbackName, filenameFromDisposition } from './people';

// Shared API helper for the admin panel.
// All requests go through `apiRequest` so that error handling and
// session expiry (401) behave the same everywhere.

export const API_BASE_URL = import.meta.env.VITE_API_BASE_URL ?? 'https://toepwar-t9vc.onrender.com';

const TOKEN_KEY = 'admin_token';
const ADMIN_KEY = 'admin_info';

// ─── Session storage ──────────────────────────────────────────────────────────
export function loadStoredSession() {
  try {
    const token = localStorage.getItem(TOKEN_KEY);
    const rawAdmin = localStorage.getItem(ADMIN_KEY);
    if (!token || !rawAdmin) return { token: null, admin: null };
    return { token, admin: JSON.parse(rawAdmin) };
  } catch {
    return { token: null, admin: null };
  }
}

export function storeSession(token, admin) {
  try {
    if (token) localStorage.setItem(TOKEN_KEY, token);
    if (admin) localStorage.setItem(ADMIN_KEY, JSON.stringify(admin));
  } catch {
    // Storage unavailable (private mode etc.) — session will just not persist.
  }
}

export function clearSession() {
  try {
    localStorage.removeItem(TOKEN_KEY);
    localStorage.removeItem(ADMIN_KEY);
  } catch {
    // ignore
  }
}

// ─── 401 handling ─────────────────────────────────────────────────────────────
const unauthorizedListeners = new Set();

/** Subscribe to "session expired / invalid token" events. Returns an unsubscribe fn. */
export function onUnauthorized(listener) {
  unauthorizedListeners.add(listener);
  return () => unauthorizedListeners.delete(listener);
}

function notifyUnauthorized() {
  clearSession();
  unauthorizedListeners.forEach((fn) => {
    try { fn(); } catch { /* ignore listener errors */ }
  });
}

// ─── Errors ───────────────────────────────────────────────────────────────────
export class ApiError extends Error {
  constructor(message, status, detail) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.detail = detail;
  }
}

/** Turn a FastAPI `detail` (string, list of {msg}, or object) into readable text. */
export function formatErrorDetail(detail, fallback = 'Request failed') {
  if (!detail) return fallback;
  if (typeof detail === 'string') return detail;
  if (Array.isArray(detail)) {
    const msgs = detail
      .map((d) => {
        if (typeof d === 'string') return d;
        if (d && d.msg) {
          const field = Array.isArray(d.loc) ? d.loc.filter((p) => p !== 'body' && p !== 'query').join('.') : '';
          return field ? `${field}: ${d.msg}` : d.msg;
        }
        return null;
      })
      .filter(Boolean);
    return msgs.length ? msgs.join('; ') : fallback;
  }
  if (typeof detail === 'object' && detail.msg) return detail.msg;
  if (typeof detail === 'object' && typeof detail.message === 'string' && detail.message) return detail.message;
  return fallback;
}

/** Readable message for any thrown error. */
export function errorMessage(err, fallback = 'Something went wrong') {
  if (!err) return fallback;
  if (err instanceof ApiError) return err.message || fallback;
  if (err instanceof TypeError) return 'Network error — could not reach the server.';
  return err.message || fallback;
}

// ─── Request ──────────────────────────────────────────────────────────────────
/**
 * @param {string} path  e.g. '/api/admin/users'
 * @param {object} opts  { token, method, body, params, auth = true, signal }
 *   - params: object of query params; null/undefined/'' values are skipped
 *   - auth: when false, a 401 is NOT treated as session expiry (used for login)
 */
function buildUrl(path, params) {
  let url = `${API_BASE_URL}${path}`;
  if (params) {
    const qs = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined && v !== null && v !== '') qs.append(k, String(v));
    });
    const s = qs.toString();
    if (s) url += `?${s}`;
  }
  return url;
}

export async function apiRequest(path, { token, method = 'GET', body, params, auth = true, signal } = {}) {
  const url = buildUrl(path, params);

  const headers = {};
  if (auth && token) headers.Authorization = `Bearer ${token}`;
  if (body !== undefined) headers['Content-Type'] = 'application/json';

  const res = await fetch(url, {
    method,
    headers,
    body: body !== undefined ? JSON.stringify(body) : undefined,
    signal,
  });

  let data = null;
  const text = await res.text();
  if (text) {
    try { data = JSON.parse(text); } catch { data = text; }
  }

  if (!res.ok) {
    const detail = data && typeof data === 'object' ? data.detail : data;
    if (res.status === 401 && auth) {
      notifyUnauthorized();
      throw new ApiError('Your session has ended. Please sign in again.', 401, detail);
    }
    throw new ApiError(formatErrorDetail(detail, `Request failed (${res.status})`), res.status, detail);
  }

  return data;
}

// ─── AI providers ─────────────────────────────────────────────────────────────
const enc = encodeURIComponent;

/** Providers (with `configured`) and every feature's effective setting and `known_models` ({provider: [models]}). */
export const getAISettings = (token) => apiRequest('/api/admin/ai/settings', { token });

/** body: { main: {provider, model}, backups: [{provider, model}] | null }  (null = default backups, [] = none) */
export const updateAISetting = (token, feature, body) =>
  apiRequest(`/api/admin/ai/settings/${enc(feature)}`, { token, method: 'PUT', body });

/** Remove the admin-panel setting ("use server setting"). */
export const resetAISetting = (token, feature) =>
  apiRequest(`/api/admin/ai/settings/${enc(feature)}`, { token, method: 'DELETE' });

export const getAIStatus = (token) => apiRequest('/api/admin/ai/status', { token });

/** Sends one tiny request to the provider. Resolves to { ok: true } or { ok: false, error }. */
export const testAIProvider = (token, provider, model = null) =>
  apiRequest(`/api/admin/ai/test/${enc(provider)}`, { token, method: 'POST', body: { model } });

// ─── Plans ────────────────────────────────────────────────────────────────────
/**
 * { plans: {plan: {limits: {feature: {mode, quota, period}}, cost_cap_usd, price_monthly_mmk, price_yearly_mmk}},
 *   upgrade_contact: {en, my}, owner_contact: {email, viber, telegram, facebook, messenger} }. A price is whole kyat, or
 *   null when not set (Free: always null). An owner contact field is "" when not set; telegram is `+` and digits or
 *   `@name`, facebook and messenger are https:// links.
 */
export const getPlans = (token) => apiRequest('/api/admin/plans', { token });

/**
 * Same shape as getPlans plus `head_change_id` and `change_id` (null when nothing changed). Replaces every plan's limits,
 * cost caps, prices and the contact texts. body.base_change_id is the head_change_id of the answer the page's values came
 * from: it is ALWAYS sent (null when there is none, which is checked too; leaving it out skips the check). 409
 * `changed_since` (with `message`) when Plans changed since. 422 detail: a string or a list.
 */
export const updatePlans = (token, body) =>
  apiRequest('/api/admin/plans', { token, method: 'PUT', body: { ...body, base_change_id: body.base_change_id ?? null } });

/** Plans' change list: { items: [{ id, area, kind, items, summary, admin_name, admin_email, created_at, undoes_id, undone_by, can_undo }], total, head_change_id, history_start }. */
export const getPlanChanges = (token, skip, limit, signal) =>
  apiRequest('/api/admin/plans/changes', { token, params: { skip, limit }, signal });

/** Puts a change's earlier values back as a new change; resolves to that change. 409 `changed_since` (with `fields`), `use_end_now`, `nothing_to_undo`, `already_undone`; 403 `price_needs_super_admin`. */
export const undoPlanChange = (token, id) =>
  apiRequest(`/api/admin/plans/changes/${enc(id)}/undo`, { token, method: 'POST' });

// ─── Scheduled plan changes ───────────────────────────────────────────────────
/**
 * { items: [{ id, name, items: [{ key, value }], before, starts_at, ends_at, last_day, has_price, status, error, ... }] }:
 * scheduled and running schedules, and those that finished in the last 90 days. Moderators can read it.
 * status: scheduled | running | done (started, no end) | ended | cancelled | missed | failed.
 */
export const getPlanSchedules = (token, signal) => apiRequest('/api/admin/plans/schedules', { token, signal });

/**
 * Schedules the fields the edited form changes. body: the whole Plans form (as updatePlans) plus `name`, `starts_at` (an ISO
 * time with its +06:30 offset) and `last_day` (a date or null); base_change_id is ALWAYS sent (null too, which is checked).
 * Resolves to the schedule. 409 `changed_since` / `schedule_overlap`; 422 (dates, `not_schedulable`, `no_changes`); 403 `price_needs_super_admin`.
 */
export const createPlanSchedule = (token, body) =>
  apiRequest('/api/admin/plans/schedules', { token, method: 'POST', body: { ...body, base_change_id: body.base_change_id ?? null } });

/** Cancels a schedule that has not started. 409 `not_scheduled`; 403 `price_needs_super_admin` for a price. */
export const cancelPlanSchedule = (token, id) =>
  apiRequest(`/api/admin/plans/schedules/${enc(id)}/cancel`, { token, method: 'POST' });

/** Ends a running schedule at once. 409 `not_running`; 422 with a reason (it stays running); 403 `price_needs_super_admin` for a price. */
export const endPlanScheduleNow = (token, id) =>
  apiRequest(`/api/admin/plans/schedules/${enc(id)}/end-now`, { token, method: 'POST' });

// ─── App control ──────────────────────────────────────────────────────────────
/** { settings, switches: [{ key, name_en }], head_change_id }. */
export const getAppControl = (token) => apiRequest('/api/admin/app-control', { token });

/**
 * The settings document plus `change_id` and `head_change_id`. base_change_id (the head_change_id of the answer the page's
 * values came from) is always sent, null included; 409 `changed_since` (with `message`) when App control changed since.
 */
export const updateAppControl = (token, body) =>
  apiRequest('/api/admin/app-control', { token, method: 'PUT', body: { ...body, base_change_id: body.base_change_id ?? null } });

/** App control's and the announcements' change list together, same shape as getPlanChanges. */
export const getAppControlChanges = (token, skip, limit, signal) =>
  apiRequest('/api/admin/app-control/changes', { token, params: { skip, limit }, signal });

/** Undoes an App control or announcement change; resolves to the new change. Same refusals as undoPlanChange. */
export const undoAppControlChange = (token, id) =>
  apiRequest(`/api/admin/app-control/changes/${enc(id)}/undo`, { token, method: 'POST' });

export const getUserPlanHistory = (token, userId) => apiRequest(`/api/admin/users/${enc(userId)}/plan-history`, { token });

/** { plan, features: {feature: {mode, used, limit, period}}, month_spend_usd, cost_cap_usd, cost_cap_reached } */
export const getUserUsage = (token, userId) => apiRequest(`/api/admin/users/${enc(userId)}/usage`, { token });

/** Clears this period's counts and the cost-cap flag for the user (admins only). */
export const resetUserUsage = (token, userId) =>
  apiRequest(`/api/admin/users/${enc(userId)}/reset-usage`, { token, method: 'POST' });

// AI usage report rows (/api/admin/ai-usage/users) are a person (user_id), a family book's own spend (book_id,
// "Family · <name>") or every deleted family's spend (both null, "No owner (deleted family or admin Try it)").
/** A report row's React key. */
export const aiUsageRowKey = (row) => row.user_id ?? row.book_id ?? 'deleted-family';

/** The path of a report row's usage records, or null when it has none (the "No owner" row). */
export const aiUsageDetailPath = (row) => {
  if (row?.user_id) return `/api/admin/ai-usage/user/${enc(row.user_id)}`;
  if (row?.book_id) return `/api/admin/ai-usage/book/${enc(row.book_id)}`;
  return null;
};

// ─── Numbers & times ──────────────────────────────────────────────────────────
/** { settings: [{key, kind, group, label, note, default, min, max, value, changed}], version } */
export const getTunables = (token) => apiRequest('/api/admin/tunables', { token });

/** body: { values: {key: value}, version }. Same shape as getTunables. 422 detail {code, errors: {key: message}}; 409 detail {code, message}. */
export const updateTunables = (token, body) => apiRequest('/api/admin/tunables', { token, method: 'PUT', body });

// ─── Upgrade requests ─────────────────────────────────────────────────────────
/**
 * status: 'pending' (default) | 'done' | 'dismissed'. Resolves to
 * [{ id, user_id, name, email, current_plan, is_trial, trial_ends_at, requested_plan, is_renewal, note, viber_number,
 *    billing ('month' | 'year' | null), created_at, status, handled_at }].
 * is_renewal: a pending request for the paid plan the user has now (they ask to extend it); false once handled.
 */
export const getUpgradeRequests = (token, params = {}) =>
  apiRequest('/api/admin/upgrade-requests', { token, params });

/**
 * { pending, mine }: the pending count and how many are assigned to the caller (`mine` is null for a moderator,
 * who has no Mine tab).
 */
export const getUpgradeRequestCounts = (token) => apiRequest('/api/admin/upgrade-requests/counts', { token });

/** The admins and super admins a request can be assigned to: { items: [{ id, name, role }] } (admins and up). */
export const getAssignees = (token) => apiRequest('/api/admin/assignees', { token });

/** Admins only. `adminId` null unassigns. Resolves to the request row. 422 `not_assignable`, 409 `request_already_handled`. */
export const assignUpgradeRequest = (token, id, adminId) =>
  apiRequest(`/api/admin/upgrade-requests/${enc(id)}/assignee`, { token, method: 'PUT', body: { admin_id: adminId } });

/**
 * One page of feedback. `assigned`: 'me' (admins only; 403 for a moderator), 'none' or an admin id. Empty values
 * are left out of the request. Each row has `assigned_to: { id, name } | null`, `reply_count` and `last_reply_at`.
 */
export const getFeedback = (token, { category, status, assigned, skip = 0, limit = 25 } = {}) =>
  apiRequest('/api/admin/feedback', { token, params: { category: category || undefined, status: status || undefined, assigned: assigned || undefined, skip, limit } });

/** { total, pending, waiting, reviewed, resolved, mine (null for a moderator), average_rating }. */
export const getFeedbackStats = (token) => apiRequest('/api/admin/feedback/stats', { token });

/** Admins only. `adminId` null unassigns. Resolves to the feedback row. 422 `not_assignable`, 404 when gone. */
export const assignFeedback = (token, id, adminId) =>
  apiRequest(`/api/admin/feedback/${enc(id)}/assignee`, { token, method: 'PUT', body: { admin_id: adminId } });

/**
 * Admins only. body: { ids: [1..100], action: 'assign', admin_id (null unassigns) } or { ids, action: 'status',
 * status }. Resolves to { done: [ids], failed: [{ id, reason, message }] }. 422 `not_assignable` refuses it all.
 */
export const bulkFeedback = (token, body) => apiRequest('/api/admin/feedback/bulk', { token, method: 'POST', body });

/** Admins only. Answers the person in the app inbox. `then`: 'reviewed' | 'waiting' | 'resolved'. Resolves to { devices, status }. */
export const replyFeedback = (token, id, { message, then = 'reviewed' }) =>
  apiRequest(`/api/admin/feedback/${enc(id)}/reply`, { token, method: 'POST', body: { message, then } });

/**
 * Admins only. Renews a person "as before". body: { months, amount_received_mmk (null = today's list price),
 * expected_end (the offer's `current_end`, sent back exactly as the server gave it), upgrade_request_id? }.
 * Resolves to { plan, ends_at, payment }. 409 `changed` or `not_offered`.
 */
export const renewUser = (token, userId, { months, amount_received_mmk = null, expected_end = null, upgrade_request_id } = {}) => {
  const body = { months, amount_received_mmk, expected_end };
  if (upgrade_request_id) body.upgrade_request_id = upgrade_request_id;
  return apiRequest(`/api/admin/users/${enc(userId)}/renew`, { token, method: 'POST', body });
};

/** Admins only. 409 when the request is not pending any more. */
export const markUpgradeRequestDone = (token, id) =>
  apiRequest(`/api/admin/upgrade-requests/${enc(id)}/done`, { token, method: 'POST' });

export const dismissUpgradeRequest = (token, id) =>
  apiRequest(`/api/admin/upgrade-requests/${enc(id)}/dismiss`, { token, method: 'POST' });

/**
 * Admins only. Grants the requested plan for the request's length; expiresAt (ISO) overrides the end date.
 * amountMmk: whole kyat received (a number), or null/undefined to let the server use the list price.
 * Resolves to the request, with `payment` ({months, amount_mmk, source} or null) for what was recorded.
 */
export const grantUpgradeRequest = (token, id, expiresAt, amountMmk = null) => {
  const body = {};
  if (expiresAt) body.expires_at = expiresAt;
  if (amountMmk != null) body.amount_received_mmk = amountMmk;
  return apiRequest(`/api/admin/upgrade-requests/${enc(id)}/grant`, { token, method: 'POST', body });
};

// ─── Money: the "Amount received" box ─────────────────────────────────────────
export const MAX_AMOUNT_MMK = 100_000_000;

/** "45,000 Ks" */
export const fmtKs = (n) => `${Number(n).toLocaleString('en-US')} Ks`;

/** The box's text as { value: whole kyat | null (empty), problem: message | null }. */
export function parseAmount(text) {
  const t = String(text ?? '').replace(/[,\s]/g, ''); // "45,000" and "45 000" are fine
  if (t === '') return { value: null, problem: null };
  if (!/^\d+$/.test(t) || Number(t) > MAX_AMOUNT_MMK) return { value: null, problem: 'Whole kyat, 0 to 100,000,000.' };
  return { value: Number(t), problem: null };
}

/**
 * What a save recorded, to add to the success notice: ", 45,000 Ks recorded", ", recorded as free" or "". When an
 * amount was typed (`typed` true) and nothing was recorded, ", no payment recorded".
 */
export const paymentNote = (payment, typed = false) => {
  if (!payment) return typed ? ', no payment recorded' : '';
  return payment.amount_mmk === 0 ? ', recorded as free' : `, ${fmtKs(payment.amount_mmk)} recorded`;
};

/**
 * What the plan editor would record for this person with an empty box. Admins and super admins only (moderators get
 * 403). expires_at: ISO datetime, or empty for no end date. Resolves to
 * { records, months, amount_mmk, source, list_price_mmk, reason }.
 */
export const getPaymentPreview = (token, { user_id, plan, expires_at }, signal) =>
  apiRequest('/api/admin/money/preview', { token, params: { user_id, plan, expires_at }, signal });

// ─── Money tab (super admins; every route is 403 for anyone else) ─────────────
const MONEY = '/api/admin/money';

/**
 * { rate: {mmk_per_usd, from_month}|null, estimated_rows, this_month, last_month, all_time, months: [12, oldest first] }.
 * A period is { month?, money_in_mmk, estimated_mmk, ai_cost_usd, bills_mmk, bills_usd, costs_mmk|null, profit_mmk|null }
 * (costs and profit are null while no rate is set).
 */
export const getMoneySummary = (token, signal) => apiRequest(`${MONEY}/summary`, { token, signal });

/** Newest first. Resolves to { items: [{id, user_id, user_email, plan, months, amount_mmk, source, list_price_mmk, paid_at}], total }. */
export const getMoneyPayments = (token, skip, limit, signal) =>
  apiRequest(`${MONEY}/payments`, { token, params: { skip, limit }, signal });

export const editPaymentAmount = (token, id, amount) =>
  apiRequest(`${MONEY}/payments/${enc(id)}`, { token, method: 'PUT', body: { amount_mmk: amount } });

export const removePayment = (token, id) => apiRequest(`${MONEY}/payments/${enc(id)}`, { token, method: 'DELETE' });

/** Resolves to { updated }. */
export const repriceEstimates = (token) => apiRequest(`${MONEY}/payments/reprice-estimates`, { token, method: 'POST' });

/** Bills: [{id, name, amount, currency 'usd'|'mmk', every 'month'|'year', from_month 'YYYY-MM', to_month|null}]. */
export const getBills = (token, signal) => apiRequest(`${MONEY}/bills`, { token, signal });

/** body: { name, amount, currency, every, from_month }. */
export const addBill = (token, body) => apiRequest(`${MONEY}/bills`, { token, method: 'POST', body });

/** body: { amount, currency, every }, from this month; earlier months keep the old price. */
export const changeBillPrice = (token, id, body) =>
  apiRequest(`${MONEY}/bills/${enc(id)}/change`, { token, method: 'POST', body });

export const stopBill = (token, id, toMonth) =>
  apiRequest(`${MONEY}/bills/${enc(id)}/stop`, { token, method: 'POST', body: { to_month: toMonth } });

export const removeBill = (token, id) => apiRequest(`${MONEY}/bills/${enc(id)}`, { token, method: 'DELETE' });

/** Every rate ever set: [{id, mmk_per_usd, from_month 'YYYY-MM'}]. */
export const getMoneyRates = (token, signal) => apiRequest(`${MONEY}/rates`, { token, signal });

/** Kyat per $1, from a month ('YYYY-MM'). */
export const setRate = (token, mmkPerUsd, fromMonth) =>
  apiRequest(`${MONEY}/rates`, { token, method: 'POST', body: { mmk_per_usd: mmkPerUsd, from_month: fromMonth } });

/**
 * Profit per plan for a month ('YYYY-MM'; omitted = this month): { month, so_far, at, rate: { mmk_per_usd, from_month } | null,
 * rows: [{ plan: free|trial|plus|pro, people, money_in_mmk, ai_cost_usd, ai_cost_mmk, bills_mmk, profit_mmk,
 * ai_cost_per_person_usd, profit_per_person_mmk }], unlinked: { ai_cost_usd, ai_cost_mmk }, totals }. Every *_mmk cost and
 * profit is null without a rate. Here bills_mmk is ALL the month's bills in kyat (dollar bills converted), not the
 * Money summary's kyat-only bills. Super admin only.
 */
export const getPerPlan = (token, month, signal) => apiRequest(`${MONEY}/per-plan`, { token, params: { month }, signal });

/** Every change to a month's rate, newest first: { items: [{ id, from_month, mmk_per_usd, previous_mmk_per_usd, admin_email, admin_name, changed_at, before_history }] }. */
export const getRateChanges = (token, month, signal) => apiRequest(`${MONEY}/rates/changes`, { token, params: { month }, signal });

/** The month's bookkeeping CSV ('YYYY-MM'; 422 month_in_future). Logged as `bookkeeping_exported`. Super admin only. */
export const downloadBookkeeping = (token, month) => downloadCsv(token, `${MONEY}/bookkeeping.csv`, { month });

// ─── Overview trends ──────────────────────────────────────────────────────────
/**
 * days: 30 | 90. Resolves to { days, signups: [{date 'YYYY-MM-DD', count}], active: [{date, count}], signups_total,
 * signups_prev_total, active_total, active_prev_total }. Lists are oldest first, `days` long, zero-filled.
 * active_total counts distinct people, so it is not the sum of the daily counts.
 */
export const getTrends = (token, days, signal) =>
  apiRequest('/api/admin/stats/trends', { token, params: { days }, signal });

/** AI usage totals from `start` (an ISO time) on; readable by moderators. Resolves to { total_cost_usd, total_users, ... }. */
export const getAiUsageStats = (token, start, signal) =>
  apiRequest('/api/admin/ai-usage/stats', { token, params: { start_date: start }, signal });

// ─── Activity logs (super admin) ──────────────────────────────────────────────
/** `params` may carry `kind` (changes | sign_ins | downloads); leave it out for everything (an empty kind is refused). */
export const getAdminLogs = (token, params = {}, signal) => apiRequest('/api/admin/logs', { token, params, signal });

/**
 * The Overview's Needs attention figures (moderator and up): { upgrade_requests: { pending, oldest_at },
 * feedback: { pending, bugs }, ai: { failing: [{ id, label, backup_answers_1h }] }, broadcasts: { scheduled, next_at },
 * jobs: { failed_24h, failing: [{ id, name }] } | null, alerts: { open } | null }. `jobs` and `alerts` are null below super admin.
 */
export const getAttention = (token, signal) => apiRequest('/api/admin/attention', { token, signal });

export const getAdminLogFilters = (token) => apiRequest('/api/admin/logs/filters', { token });

// ─── Background jobs, server health and mail (super admin) ────────────────────
/**
 * { server: { started_at, commit, scheduler_running }, jobs: [{ id, name, schedule, run_now, running, next_run_at,
 * last_run, runs_24h, failed_24h, failing }], local_jobs: [{ id, name, time, day, done_24h, failed_24h }] }. `last_run` is
 * { id, job_id, started_at, finished_at, status, trigger, triggered_by, summary, problems, duration_ms, error } or null.
 * `failing` is the alert rule's own test (its last runs all went wrong, as many as it takes to send an alert).
 */
export const getJobs = (token, signal) => apiRequest('/api/admin/jobs', { token, signal });

/** Newest first. Resolves to { items: [run] } (limit 1-100); 404 detail {code: 'job_not_found'}. */
export const getJobRuns = (token, id, limit = 24, signal) =>
  apiRequest(`/api/admin/jobs/${enc(id)}/runs`, { token, params: { limit }, signal });

/** 202 { started: true }; 404 job_not_found; 409 job_not_runnable | job_running; 503 scheduler_off (all detail {code, message}). */
export const runJobNow = (token, id) => apiRequest(`/api/admin/jobs/${enc(id)}/run`, { token, method: 'POST' });

/**
 * Every part on its own; a part that failed is { error: 'unavailable' }. { server, database, disk, memory (null where
 * the server has no /proc; its tone may be null), load, scheduler, email, telegram, ai, things, checked_at }.
 */
export const getHealth = (token, signal) => apiRequest('/api/admin/health', { token, signal });

/** { configured, host, port, security, username, from, password_set, tls_verify, warnings, using_fallback, stats }. Never the password. */
export const getMailSettings = (token, signal) => apiRequest('/api/admin/mail', { token, signal });

/** Sends one email to the signed-in admin. Resolves to { sent: true, to }; 429 detail {code: 'test_email_too_soon'}; 502 detail {code: 'mail_failed', error}. */
export const sendTestEmail = (token) => apiRequest('/api/admin/mail/test', { token, method: 'POST' });

// ─── Alerts & summary (super admin) ───────────────────────────────────────────
/**
 * { rules: [{ id, title, when, on, telegram, email, email_allowed }], summary: { on, time, telegram, email, include },
 * include_options: [{ id, label, default }], channels: { telegram: { configured, chat, last_error, last_sent_at },
 * email: { configured, alert_recipients, summary_recipients } }, me: { alert_email, summary_email },
 * open_alerts: [event], recent: [event] }. An event is { id, rule, title, key, label, once, opened_at, last_sent_at,
 * sent_count, value, resolved_at, closed_quietly }. `closed_quietly`: it was closed without a "Fixed" message (its day
 * ended, its alert was switched off, or its job is gone).
 */
export const getAlerts = (token, signal) => apiRequest('/api/admin/alerts', { token, signal });

/** body: { rules?: [{ id, on?, telegram?, email? }], summary?: { on?, time?, telegram?, email?, include? } }, only what changes. Resolves to the GET shape; 422 with the server's sentence. */
export const saveAlerts = (token, body) => apiRequest('/api/admin/alerts', { token, method: 'PUT', body });

/** body: { alert_email?, summary_email? } for the signed-in super admin only. Resolves to { alert_email, summary_email }. */
export const saveMyAlertChoices = (token, body) => apiRequest('/api/admin/alerts/me', { token, method: 'PUT', body });

/** Resolves to { telegram: 'sent' | 'off' | 'failed', telegram_error, email: { sent, failed } | null }; 429 detail {code: 'alert_test_too_soon'}. */
export const sendTestAlert = (token) => apiRequest('/api/admin/alerts/test', { token, method: 'POST' });

/** Today's daily summary as it would be sent: { day, subject, text, html }. Sends nothing. */
export const getSummaryPreview = (token, signal) => apiRequest('/api/admin/alerts/summary-preview', { token, signal });

// ─── Person actions (user detail modal) ───────────────────────────────────────
const userPath = (id, tail) => `/api/admin/users/${enc(id)}/${tail}`;

/** 409 detail {code: 'already_suspended', message} when already suspended. */
export const suspendUser = (token, id, reason) =>
  apiRequest(userPath(id, 'suspend'), { token, method: 'POST', body: { reason } });

/** 409 detail {code: 'not_suspended', message}. */
export const unsuspendUser = (token, id) => apiRequest(userPath(id, 'unsuspend'), { token, method: 'POST' });

/** Resolves to { devices_removed }. */
export const signOutUser = (token, id) => apiRequest(userPath(id, 'sign-out'), { token, method: 'POST' });

/** The currency list, in position order, switched-off ones included (no sign-in).
 *  Resolves to { items: [{code, symbol, name, name_my, decimals, position, active}] }. */
export const getCurrencies = () => apiRequest('/api/currencies', { auth: false });

/** body: { name?, default_currency? (an active currency code from getCurrencies) }. Resolves to the updated detail. */
export const updateUserProfile = (token, id, body) =>
  apiRequest(userPath(id, 'profile'), { token, method: 'PUT', body });

/** Super admin only. Resolves to { email }; 409 detail {code: 'email_taken'}. */
export const changeUserEmail = (token, id, email) =>
  apiRequest(userPath(id, 'email'), { token, method: 'PUT', body: { email } });

/** Resolves to { sent: true }; 409 detail {code: 'reset_code_not_sent', reason, retry_at, message}. */
export const sendUserResetCode = (token, id) => apiRequest(userPath(id, 'reset-code'), { token, method: 'POST' });

/** body: { title, message, notification_type: 'system_broadcast' | 'admin_announcement' }. Resolves to { devices }. */
export const messageUser = (token, id, body) => apiRequest(userPath(id, 'message'), { token, method: 'POST', body });

// ─── Sign-in, trial days, "Fix it", notes and tags on a person (write roles; moderators may read notes and tags) ─────
const postUser = (token, id, tail) => apiRequest(userPath(id, tail), { token, method: 'POST' });

/** Resolves to { unlocked: true }; 409 detail {code: 'not_locked'}. */
export const unlockResetCodes = (token, id) => postUser(token, id, 'unlock-reset-codes');

/** days 1-90, reason optional (goes to the Activity log). Resolves to { trial_ends_at, previous_ends_at, devices }; 409 detail {code: 'no_trial'}. */
export const giveTrialDays = (token, id, days, reason) =>
  apiRequest(userPath(id, 'trial-days'), { token, method: 'POST', body: reason ? { days, reason } : { days } });

/** Resolves to { released: n }; 409 detail {code: 'nothing_stuck' | 'still_running'}. */
export const releaseStuckReport = (token, id) => postUser(token, id, 'fix/release-stuck-report');

/** 202 { queued: true, retry_at }; 409 detail {code: 'plan_locked' | 'cost_cap' | 'too_soon' (+ retry_at) | 'no_book' | 'user_suspended' | 'reports_paused'}. */
export const regenerateInsight = (token, id) => postUser(token, id, 'fix/regenerate-insight');

/** Resolves to { devices: n }. */
export const refreshPlan = (token, id) => postUser(token, id, 'fix/refresh-plan');

/** Newest first. Resolves to { items: [{ id, user_id, admin_id, admin_name, admin_email, body, created_at, edited_at, mine }] }. */
export const getNotes = (token, id) => apiRequest(userPath(id, 'notes'), { token });
export const addNote = (token, id, body) => apiRequest(userPath(id, 'notes'), { token, method: 'POST', body: { body } });
/** Author only (403 detail {code: 'not_author'}). */
export const editNote = (token, noteId, body) =>
  apiRequest(`/api/admin/notes/${enc(noteId)}`, { token, method: 'PATCH', body: { body } });
/** The author or any super admin. Resolves to { deleted: true }. */
export const deleteNote = (token, noteId) => apiRequest(`/api/admin/notes/${enc(noteId)}`, { token, method: 'DELETE' });

/** Resolves to { items: [{ id, name, tone, created_at, count }] } (count = people with the tag). */
export const getTags = (token) => apiRequest('/api/admin/tags', { token });
/** tone: 'jade' | 'gold' | 'blue' | 'red' | 'grey'. 409 detail {code: 'tag_exists'}. */
export const createTag = (token, { name, tone }) => apiRequest('/api/admin/tags', { token, method: 'POST', body: { name, tone } });
/** body: { name?, tone? }. */
export const updateTag = (token, id, body) => apiRequest(`/api/admin/tags/${enc(id)}`, { token, method: 'PATCH', body });
/** Resolves to { removed_from: n }. */
export const deleteTag = (token, id) => apiRequest(`/api/admin/tags/${enc(id)}`, { token, method: 'DELETE' });
/** Replaces the person's tags. Resolves to { tags: [{ id, name, tone }] }. */
export const setUserTags = (token, id, tagIds) => apiRequest(userPath(id, 'tags'), { token, method: 'PUT', body: { tag_ids: tagIds } });

// ─── Deleting a person: a 30-day hold, then removed for good (super admin only) ────────────────────────────
/**
 * Holds the account for 30 days (hidden everywhere, signed out, nothing else touched). `reason` (optional, at most 200
 * characters) goes in the JSON body, never the URL. Resolves to { deleted: true, removed_on } (an ISO instant);
 * 404 detail {code: 'not_found'}; 409 detail {code: 'already_deleted'}; 422 for a reason that is too long.
 */
export const deleteUser = (token, id, reason) => {
  const text = typeof reason === 'string' ? reason.trim() : '';
  return apiRequest(`/api/admin/users/${enc(id)}`, text ? { token, method: 'DELETE', body: { reason: text } } : { token, method: 'DELETE' });
};

/** The held accounts, newest deletion first. Resolves to { items: [{ id, name, email, plan, deleted_at, removed_on, days_left, deleted_by: { id, name, email } | null, reason }] }. */
export const getDeletedUsers = (token, signal) => apiRequest('/api/admin/deleted-users', { token, signal });

/** Resolves to { restored: true }; 404 detail {code: 'not_found'}; 409 detail {code: 'not_deleted'}. */
export const restoreUser = (token, id) => apiRequest(`/api/admin/deleted-users/${enc(id)}/restore`, { token, method: 'POST' });

/** Removes a held account for good, now. Resolves to { removed: true }; 404 not_found; 409 detail {code: 'not_deleted' | 'confirm_mismatch'}. */
export const removeUserNow = (token, id, confirmEmail) =>
  apiRequest(`/api/admin/deleted-users/${enc(id)}/remove`, { token, method: 'POST', body: { confirm_email: confirmEmail } });

// ─── Several people at once (write roles) ─────────────────────────────────────
/**
 * One action on up to 100 ticked people. body: { user_ids, action: 'message' | 'give_plan' | 'extend_plan' | 'add_tag' |
 * 'remove_tag', ...fields of that action }. Resolves to { done: [ids], failed: [{ id, reason, message }] }; a person
 * failing does not stop the rest. 404 detail {code: 'tag_not_found'} before anyone is touched; 422 for a bad body.
 */
export const bulkUsers = (token, body) => apiRequest('/api/admin/users/bulk', { token, method: 'POST', body });

// ─── Saved groups ─────────────────────────────────────────────────────────────
/**
 * Every group with its count now (moderators and up): { items: [{ id, name, rules: [{ field, op, value }], count,
 * last_used_at, created_by_name, updated_at, scheduled_broadcasts }] }. `count` is everyone who matches, suspended people
 * too, exactly as the Users list filtered by the group.
 */
export const getGroups = (token, signal) => apiRequest('/api/admin/groups', { token, signal });
/** Admins only. body: { name, rules }. Resolves to the group as the list shows it. 409 `group_exists` / `too_many_groups`, 422 `invalid_rules` {code, message}. */
export const createGroup = (token, body) => apiRequest('/api/admin/groups', { token, method: 'POST', body });
/** Admins only. body: { name, rules }. Resolves to the group. 404 `group_not_found`, plus the refusals of createGroup. */
export const updateGroup = (token, id, body) => apiRequest(`/api/admin/groups/${enc(id)}`, { token, method: 'PUT', body });
/** Admins only. Resolves to { deleted: true }; a broadcast already scheduled with it keeps its copy of the rules. 404 `group_not_found`. */
export const deleteGroup = (token, id) => apiRequest(`/api/admin/groups/${enc(id)}`, { token, method: 'DELETE' });
/** Admins only. The rules as they are typed: { count (as the Users list), sample: [{ id, name, email }] } (the 20 newest; emails masked by the server's rules). 422 `invalid_rules`. */
export const previewGroup = (token, rules, signal) =>
  apiRequest('/api/admin/groups/preview', { token, method: 'POST', body: { rules }, signal });
/** Moderators and up. Who a broadcast to the saved group would reach now: { count, with_push }, suspended people left out. 404 `group_not_found`. */
export const getGroupCount = (token, id, signal) => apiRequest(`/api/admin/groups/${enc(id)}/count`, { token, signal });

/** How many people match the list's filters (search, subscription_type, status, tag, group). Resolves to { count }. */
export const countUsers = (token, params, signal) => apiRequest('/api/admin/users/count', { token, params, signal });

/**
 * A CSV file from any export route (`path`, with its query `params`). A direct fetch, not apiRequest: the body is
 * read as a blob so the file keeps its byte order mark. Resolves to { blob, filename, truncated } where `truncated`
 * is true when the server cut the file (it sends `X-Truncated: 1`).
 */
export async function downloadCsv(token, path, params) {
  const res = await fetch(buildUrl(path, params), { headers: { Authorization: `Bearer ${token}` } });
  if (!res.ok) {
    let detail = null;
    try { detail = (await res.json())?.detail ?? null; } catch { /* not JSON */ }
    if (res.status === 401) {
      notifyUnauthorized();
      throw new ApiError('Your session has ended. Please sign in again.', 401, detail);
    }
    throw new ApiError(formatErrorDetail(detail, `Request failed (${res.status})`), res.status, detail);
  }
  return {
    blob: await res.blob(),
    filename: filenameFromDisposition(res.headers.get('Content-Disposition'), csvFallbackName()),
    truncated: res.headers.get('X-Truncated') === '1',
  };
}

/** The CSV of the people the list shows (params: the list's filters and `sort`); cut at 10,000 people. */
export const downloadUsersCsv = (token, params) => downloadCsv(token, '/api/admin/users/export.csv', params);

// ─── Growth ───────────────────────────────────────────────────────────────────
/**
 * The sign-up funnel for a month ('YYYY-MM'; omitted = the server's last full month): { month, today, steps: [{ id,
 * count, counted }], previous: { month, steps }, first_entry_median_minutes, weeks: [{ week_start, people, shares }] }.
 * Moderators and up. 422 detail {code: 'month_in_future'} for a month that has not started.
 */
export const getFunnel = (token, month, signal) => apiRequest('/api/admin/growth/funnel', { token, params: { month }, signal });

/** The funnel as a CSV file (super admin only). Logged as `funnel_exported`. */
export const downloadFunnelCsv = (token, month) => downloadCsv(token, '/api/admin/growth/funnel.csv', { month });

/**
 * Renewals and conversion for a month ('YYYY-MM'; omitted = the server's last full month): { month, grace_days,
 * renewal: { due, renewed, waiting, lapsed, rate }, renewal_previous, trial_to_paid: { from, to, joined, trial, asked,
 * paid, paid_after_asking, trials_running, rate, previous_rate }, trial_days, ending_7d: { count, monthly_mmk },
 * back_on_free_30d, paid_over_time: { history_start, months: [{ month, plus, pro, so_far }] }, reminders: { month,
 * ends_soon_days, rows: [{ kind, sent, renewed, lapsed }] } }. Moderators and up; monthly_mmk is null unless a super admin.
 */
export const getRenewals = (token, month, signal) => apiRequest('/api/admin/growth/renewals', { token, params: { month }, signal });

/** Paid plans ending in the next `days` (7, 14 or 30) days: { items: [{ user_id, name, email, plan, ends_at, days_left, status, monthly_mmk }], total, monthly_mmk }. */
export const getEnding = (token, days, skip, limit, signal) =>
  apiRequest('/api/admin/growth/ending', { token, params: { days, skip, limit }, signal });

/** People back on Free in the last `days` days: { items: [{ user_id, name, email, was_on, ended_at, paid_months }], total }. */
export const getLapsed = (token, days, skip, limit, signal) =>
  apiRequest('/api/admin/growth/lapsed', { token, params: { days, skip, limit }, signal });

/** The ending (`list` 'ending', days 7/14/30) or lapsed (`list` 'lapsed') list as a CSV file (super admin only). Logged as `renewals_exported`. */
export const downloadRenewalsCsv = (token, list, days) => downloadCsv(token, '/api/admin/growth/renewals.csv', { list, days });

// ─── Admin accounts (super admin)─────────────────────────────────────────────
/** role: 'super_admin' | 'admin' | 'moderator'. Resolves to the updated admin; 400 own_role, 409 last_super_admin. */
export const changeAdminRole = (token, adminId, role) =>
  apiRequest(`/api/admin/admins/${enc(adminId)}/role`, { token, method: 'PUT', body: { role } });

/** Resolves to { sent: true }; 409 detail {code: 'reset_code_not_sent', reason, retry_at, message}. */
export const sendAdminResetCode = (token, adminId) =>
  apiRequest(`/api/admin/admins/${enc(adminId)}/reset-code`, { token, method: 'POST' });

// ─── Forgot password (public, no token) ───────────────────────────────────────
/** Always resolves to { message }; it never says whether the address is an admin. */
export const requestAdminReset = (email) =>
  apiRequest('/api/admin/forgot-password/request', { method: 'POST', body: { email }, auth: false });

/** body: { email, code, new_password, confirm_password }. Resolves to { message }; 400 for a bad code or password. */
export const resetAdminPassword = (body) =>
  apiRequest('/api/admin/forgot-password/reset', { method: 'POST', body, auth: false });

// ─── Ko Toe Pwar's personality and Myanmar style ──────────────────────────────
/** { max, texts: { personality, myanmar } }, each { default, override: null | { text, version, default_changed, updated_by, updated_at, invalid? } }. */
export const getPersona = (token) => apiRequest('/api/admin/persona', { token });

/** which: 'personality' | 'myanmar'. Resolves to the override, or null when the text equals the default. 409 detail {code: 'text_conflict'}. */
export const savePersona = (token, which, text, version) =>
  apiRequest(`/api/admin/persona/${enc(which)}`, { token, method: 'PUT', body: { text, version } });

/** Resolves to { reset: true }; 404 when nothing is saved; 409 detail {code: 'text_conflict'}. */
export const resetPersona = (token, which, version) =>
  apiRequest(`/api/admin/persona/${enc(which)}`, { token, method: 'DELETE', params: { version } });

/** body: { kind: 'chat' | 'report', question, personality, myanmar }. Chat resolves to { answer }, report to { english, myanmar }. 429 try_limit, 502 ai_unavailable. */
export const tryPersona = (token, body) => apiRequest('/api/admin/persona/try', { token, method: 'POST', body });

// ─── Categories ───────────────────────────────────────────────────────────────
/**
 * { inflow: [main], outflow: [main] } (outflow = Spending tab, inflow = Income tab). A main is
 * { id, name, name_my, icon, hidden, protected, subs: [sub] }; a sub is { id, name, name_my, hidden, protected }.
 * Hidden ones are included, in display order. Errors: detail {code, message}.
 */
export const getCategories = (token) => apiRequest('/api/admin/categories', { token });

/** body: { type: 'inflow' | 'outflow', parent_id (null = new main), name, name_my?, icon? }. Resolves to the category. */
export const addCategory = (token, body) => apiRequest('/api/admin/categories', { token, method: 'POST', body });

/** body: any of { name, name_my ('' or null clears it), icon (mains only), hidden }. */
export const updateCategory = (token, id, body) =>
  apiRequest(`/api/admin/categories/${enc(id)}`, { token, method: 'PATCH', body });

/** body: { type, parent_id (null for mains), ids } with the full sibling id list in the new order. Resolves to the list. */
export const reorderCategories = (token, body) =>
  apiRequest('/api/admin/categories/order', { token, method: 'PUT', body });

// ─── Currencies ───────────────────────────────────────────────────────────────
/** Every currency, switched-off ones too, in display order: { items: [{ code, symbol, name, name_my, decimals, position, active, aliases, signup_default }] }. Moderators can read. */
export const getAdminCurrencies = (token) => apiRequest('/api/admin/currencies', { token });

/**
 * body: { code (3 letters), symbol, name, name_my?, decimals (0-4), aliases?, active? }. Resolves to the currency (201).
 * 409 detail {code: 'currency_exists'} or {code: 'alias_taken', alias, currency}; 422 detail {code: 'bad_aliases'} or a list.
 */
export const addCurrency = (token, body) => apiRequest('/api/admin/currencies', { token, method: 'POST', body });

/**
 * body: any of { symbol, name, name_my ('' clears it), aliases, active }; the code and decimals are refused (422).
 * Resolves to the currency. 404 currency_not_found; 409 alias_taken, last_active, signup_currency; 422 no_changes, bad_value, bad_aliases.
 */
export const updateCurrency = (token, code, body) =>
  apiRequest(`/api/admin/currencies/${enc(code)}`, { token, method: 'PATCH', body });

/** codes: every code once, in the new order. Resolves to { items } as getAdminCurrencies. 422 detail {code: 'bad_order'}. */
export const reorderCurrencies = (token, codes) =>
  apiRequest('/api/admin/currencies/order', { token, method: 'PUT', body: { codes } });

// ─── People search ────────────────────────────────────────────────────────────
/**
 * Up to `limit` people whose name or email fits `query`: the same request, with the same parameter names, as the
 * Users list (GET /api/admin/users with search/sort/skip/limit). Used by the Ctrl K search.
 */
export const searchUsers = (token, query, signal, limit = 8) =>
  apiRequest('/api/admin/users', { token, params: { search: query, sort: 'newest', skip: 0, limit }, signal });

// ─── Roles ────────────────────────────────────────────────────────────────────
/** admin and super_admin can make changes; moderators are read-only. */
export const canWrite = (role) => role === 'admin' || role === 'super_admin';
export const isSuperAdmin = (role) => role === 'super_admin';

// ─── Date helpers ─────────────────────────────────────────────────────────────
/** Parse 'YYYY-MM-DD' (from <input type="date">) as a LOCAL date at the given time. */
export function parseLocalDate(value, endOfDay = false) {
  if (!value) return null;
  const [y, m, d] = value.split('-').map(Number);
  if (!y || !m || !d) return null;
  return endOfDay ? new Date(y, m - 1, d, 23, 59, 59, 999) : new Date(y, m - 1, d, 0, 0, 0, 0);
}

/** Format a Date as local 'YYYY-MM-DD' for <input type="date">. */
export function toLocalDateInput(date) {
  if (!date || Number.isNaN(date.getTime())) return '';
  const pad = (n) => String(n).padStart(2, '0');
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
}

// ─── App versions ────────────────────────────────────────────────────────────
export const getAppVersions = (token, params = {}) => apiRequest('/api/admin/app-versions', { token, params });
export const createAppVersion = (token, data) =>
  apiRequest('/api/admin/app-versions', { token, method: 'POST', body: data });
export const updateAppVersion = (token, versionId, data) =>
  apiRequest(`/api/admin/app-versions/${enc(versionId)}`, { token, method: 'PUT', body: data });
export const deleteAppVersion = (token, versionId) =>
  apiRequest(`/api/admin/app-versions/${enc(versionId)}`, { method: 'DELETE', token });

// ─── Broadcast history and scheduling ─────────────────────────────────────────
/** { scheduled: [row], items: [row], total }; scheduled is every scheduled row, items the rest newest first. */
export const getBroadcasts = (token, skip, limit, signal) =>
  apiRequest('/api/admin/broadcasts', { token, params: { skip, limit }, signal });

/**
 * body: { title, message, notification_type, target_users | group_id, send_at } with send_at an ISO string carrying an
 * offset. With group_id (a saved group) target_users is ignored and the group's rules are copied into the row.
 */
export const scheduleBroadcast = (token, body) =>
  apiRequest('/api/admin/broadcasts', { token, method: 'POST', body });

/**
 * Send now, held for 10 seconds (Undo = cancelBroadcast before then). body: { title, message, notification_type,
 * target_users | group_id }. 202 resolves to the row plus { undo_until (ISO), audience (people at hold time) }; 400
 * when nobody is in the audience; 404 `group_not_found`. The server has no idempotency key: never send twice.
 */
export const sendBroadcastHeld = (token, body) =>
  apiRequest('/api/admin/broadcasts/send', { token, method: 'POST', body });

/** Sends the notice only to the app account that uses the admin's own email. body: { title, message, notification_type }. Resolves to { devices }; 409 `no_app_account`, 429 `too_many_tests`. */
export const sendTestBroadcast = (token, body) =>
  apiRequest('/api/admin/broadcasts/test', { token, method: 'POST', body });

export const cancelBroadcast = (token, id) =>
  apiRequest(`/api/admin/broadcasts/${enc(id)}/cancel`, { token, method: 'POST' });

// ─── Family books (read-only for every role) ──────────────────────────────────
/** { families, members, placeholders, average_size, read_only, deleted_30d }. */
export const getFamilyBookStats = (token) => apiRequest('/api/admin/family-books/stats', { token });

/**
 * params: { plan ('free' | 'plus' | 'pro'), search (family or owner name, never an email), skip, limit (1-100) }.
 * Resolves to { items: [{ id, name, created_at, owner: { user_id, name, email, held } | null, plan, read_only, over_limit,
 * members, placeholders, entries, last_entry_at }] }, newest activity first.
 */
export const getFamilyBooks = (token, params = {}, signal) => apiRequest('/api/admin/family-books', { token, params, signal });

/**
 * One family: { family: { id, name, created_at, currency, plan, read_only, over_limit }, owner: { user_id, held } | null,
 * limits: { max_members, max_placeholders }, members: [{ id, display_name, kind, role, status, joined_at, left_at, user_id }],
 * deletions: { days, total, by_type: { entry, move, goal, budget }, by_member: [{ member_id, display_name, count }] },
 * invites: [{ id, email, status, created_at, expires_at, invited_by, linked_to }], ai_cost_month }.
 * Deleted items are counts only. 404 detail {code: 'family_not_found'}.
 */
export const getFamilyBook = (token, id) => apiRequest(`/api/admin/family-books/${enc(id)}`, { token });

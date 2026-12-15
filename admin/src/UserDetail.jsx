import { useState, useEffect, useCallback } from 'react';
import {
  Crown, Trash2, RefreshCw, Calendar, DollarSign, Target, Smartphone, User, AlertCircle,
} from 'lucide-react';
import UserActions from './UserActions';
import {
  apiRequest, errorMessage, canWrite, isSuperAdmin, parseLocalDate, toLocalDateInput, getUserPlanHistory, getUserUsage, resetUserUsage, parseAmount, paymentNote,
} from './api';
import { PLANS, planLabel, featureLabel } from './planLabels';
import { AmountReceivedField, ConfirmDialog, useConfirm, useNotify } from './ui';

const enc = encodeURIComponent;
const DAY_MS = 24 * 60 * 60 * 1000;
const PLAN_DURATIONS = [{ label: '1 Month', days: 30 }, { label: '3 Months', days: 90 }, { label: '6 Months', days: 180 }, { label: '1 Year', days: 365 }];

const fmtNum = (v) => (Number(v) || 0).toLocaleString();
const fmtUsd = (v) => `$${(Number(v) || 0).toFixed(4)}`;
const fmtDay = (d) => d.toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' });

const updateUserSubscription = (token, userId, data) =>
  apiRequest(`/api/admin/users/${enc(userId)}/subscription`, { token, method: 'PUT', body: data });
const deleteUser = (token, userId) => apiRequest(`/api/admin/users/${enc(userId)}`, { token, method: 'DELETE' });

/** The first reason the custom expiry date can't be applied, or null when it can. */
const dateProblem = (value) => {
  if (!value) return 'Please select an expiry date';
  const d = parseLocalDate(value, true); // YYYY-MM-DD as a LOCAL date, end of that day
  if (!d) return 'Invalid date';
  if (d.getTime() <= Date.now()) return 'Expiry date must be in the future';
  return null;
};

// Put the person on `plan` for `days` more days. On the plan they already have, count from the current expiry
// (when it is still ahead); on a different plan, or on a free trial (unpaid time), count from now.
const planExpiry = (user, plan, days) => {
  const now = Date.now();
  const cur = user.subscription_expires_at ? new Date(user.subscription_expires_at).getTime() : NaN;
  const onTrial = user.trial_ends_at ? new Date(user.trial_ends_at).getTime() > now : false;
  const base = !onTrial && user.subscription_type === plan && Number.isFinite(cur) && cur > now ? cur : now;
  return new Date(base + days * DAY_MS).toISOString();
};

// ─── User plan usage (inside the user window) ─────────────────────────────────
const usageText = (u) => {
  if (u.mode === 'counted') return `${fmtNum(u.used)}/${fmtNum(u.limit)} this ${u.period}`;
  return u.mode === 'included' ? 'Included' : 'Locked';
};

const UserUsagePanel = ({ token, user, writable }) => {
  const [usage, setUsage] = useState(null);
  const [error, setError] = useState(null);
  const [loading, setLoading] = useState(true);
  const [confirming, setConfirming] = useState(false);
  const [resetting, setResetting] = useState(false);
  const [resetError, setResetError] = useState(null);

  const load = useCallback(async () => {
    try {
      setUsage(await getUserUsage(token, user.id));
      setError(null);
    } catch (err) {
      setError(errorMessage(err, 'Failed to load usage'));
    } finally {
      setLoading(false);
    }
  }, [token, user.id]);

  useEffect(() => { load(); }, [load]);

  const doReset = async () => {
    setResetting(true);
    setResetError(null);
    try {
      await resetUserUsage(token, user.id);
      setConfirming(false);
      await load();
    } catch (err) {
      setConfirming(false);
      setResetError(errorMessage(err, 'Failed to reset usage'));
    } finally {
      setResetting(false);
    }
  };

  return (
    <div className="mb-8">
      <h3 className="text-xs font-bold text-slate-400 mb-4 uppercase tracking-wider">AI Usage</h3>

      {loading && !usage && <div className="p-6 flex items-center justify-center"><RefreshCw size={20} className="animate-spin text-blue-500" /></div>}

      {error && (
        <div role="alert" className="p-3 bg-red-500/5 border border-red-500/20 rounded-xl text-xs text-red-300 flex items-start gap-2 min-w-0">
          <AlertCircle size={14} className="flex-shrink-0 mt-px" />
          <span className="flex-1 min-w-0 break-words">{error}</span>
          <button onClick={() => { setLoading(true); load(); }} className="font-semibold underline flex-shrink-0">Retry</button>
        </div>
      )}

      {usage && (
        <>
          <div className="flex flex-wrap items-center gap-2 mb-3 text-sm">
            <span className="text-slate-400">Plan now</span>
            <span className="font-semibold text-slate-100">{planLabel(usage.plan)}</span>
            {usage.plan !== user.subscription_type && (
              <span className="text-xs text-slate-500">({planLabel(user.subscription_type)} has ended)</span>
            )}
            {usage.cost_cap_reached && (
              <span className="px-2.5 py-1 rounded-full border text-xs font-semibold bg-red-500/15 border-red-500/30 text-red-300">Cost cap reached</span>
            )}
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 mb-3">
            {Object.entries(usage.features).map(([feature, u]) => {
              const atLimit = u.mode === 'counted' && u.used >= u.limit;
              return (
                <div key={feature} className="px-3 py-2.5 bg-slate-900/40 rounded-xl border border-white/5 min-w-0">
                  <div className="text-xs text-slate-500 truncate">{featureLabel(feature)}</div>
                  <div className={`text-[13px] font-semibold ${atLimit ? 'text-amber-400' : u.mode === 'locked' ? 'text-slate-500' : 'text-slate-100'}`}>
                    {usageText(u)}
                  </div>
                </div>
              );
            })}
          </div>
          <div className="text-xs text-slate-400">
            AI spend this month: <span className="text-slate-200 font-semibold">{fmtUsd(usage.month_spend_usd)}</span> of a {fmtUsd(usage.cost_cap_usd)} cap
          </div>
        </>
      )}

      {resetError && <div role="alert" className="mt-3 text-xs text-red-300 break-words">{resetError}</div>}

      {writable && usage && (
        <button
          onClick={() => setConfirming(true)}
          disabled={resetting}
          className="mt-4 w-full p-3 bg-slate-500/10 border border-slate-500/30 rounded-xl text-slate-300 text-sm font-semibold hover:bg-slate-500/20 transition-colors disabled:opacity-50 flex items-center justify-center gap-2"
        >
          <RefreshCw size={14} />Reset usage
        </button>
      )}

      {confirming && (
        <ConfirmDialog
          title="Reset usage?"
          message={`${user.name || user.email} gets a fresh allowance: this week's and this month's counts go back to 0 and the cost cap restarts. The usage history for cost reports is kept.`}
          confirmLabel="Reset usage"
          tone="warning"
          busy={resetting}
          onConfirm={doReset}
          onCancel={() => setConfirming(false)}
        />
      )}
    </div>
  );
};

// ─── Plan history (inside the user window) ────────────────────────────────────
const START_LABEL = { trial: 'Trial', admin: 'Set by admin', request: 'Upgrade request', migrated: 'Before history' };
const END_LABEL = { expired: 'Expired', replaced: 'Replaced', ended_by_admin: 'Ended by admin' };

/** "name", else the e-mail, else "a removed admin" (the admin has been deleted). */
const adminName = (a) => a.name || a.email || 'a removed admin';

const historyLine = (p) => {
  const from = fmtDay(new Date(p.starts_at));
  const to = p.ended_at ? fmtDay(new Date(p.ended_at)) : p.ends_at ? fmtDay(new Date(p.ends_at)) : 'lifetime';
  const start = START_LABEL[p.source] || p.source;
  const end = p.current ? 'Current' : (END_LABEL[p.end_reason] || p.end_reason);
  return { dates: `${from} to ${to}`, start, end };
};

const PlanHistoryPanel = ({ token, user }) => {
  const [items, setItems] = useState(null);
  const [error, setError] = useState(null);
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    try {
      setItems((await getUserPlanHistory(token, user.id)).items);
      setError(null);
    } catch (err) {
      setError(errorMessage(err, 'Failed to load plan history'));
    } finally {
      setLoading(false);
    }
  }, [token, user.id]);

  useEffect(() => { load(); }, [load]);

  return (
    <div className="mb-8">
      <h3 className="text-xs font-bold text-slate-400 mb-4 uppercase tracking-wider">Plan history</h3>

      {loading && !items && <div className="p-6 flex items-center justify-center"><RefreshCw size={20} className="animate-spin text-blue-500" /></div>}

      {error && (
        <div role="alert" className="p-3 bg-red-500/5 border border-red-500/20 rounded-xl text-xs text-red-300 flex items-start gap-2 min-w-0">
          <AlertCircle size={14} className="flex-shrink-0 mt-px" />
          <span className="flex-1 min-w-0 break-words">{error}</span>
          <button onClick={() => { setLoading(true); load(); }} className="font-semibold underline flex-shrink-0">Retry</button>
        </div>
      )}

      {items && items.length === 0 && <div className="text-sm text-slate-500">No paid plans yet.</div>}

      {items && items.length > 0 && (
        <div className="rounded-xl border border-white/5 divide-y divide-white/5">
          {items.map((p) => {
            const line = historyLine(p);
            return (
              <div key={p.id} className="px-4 py-3 text-[13px] min-w-0">
                <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
                  <span className="font-semibold text-slate-100">{planLabel(p.plan)}</span>
                  <span className="text-slate-300">{line.dates}</span>
                </div>
                <div className="text-xs text-slate-500 break-words">
                  {line.start}{p.granted_by ? ` by ${adminName(p.granted_by)}` : ''}
                  {' · '}
                  {line.end}{p.ended_by ? ` by ${adminName(p.ended_by)}` : ''}
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
};

const initialDate = (user, plan) =>
  (user.subscription_type === plan && user.subscription_expires_at ? toLocalDateInput(new Date(user.subscription_expires_at)) : '');

/**
 * The selected person's window: plan controls, account actions, usage, statistics and delete.
 * The Dashboard owns the person (`user`) and the list; this reports back through
 * `onClose`, `onListChanged` (reload the list), `onRefresh` (re-read this person; rejects on failure) and `onDeleted`.
 */
const UserDetail = ({ token, user, adminRole, onClose, onListChanged, onRefresh, onDeleted }) => {
  const writable = canWrite(adminRole);
  const isSuper = isSuperAdmin(adminRole);
  const askConfirm = useConfirm();
  const notify = useNotify();
  const who = `${user.name || user.email} (${user.email})`;

  // The plan chosen in the picker; the window is re-created for each person (keyed by id), so this starts fresh.
  const [planPick, setPlanPick] = useState(user.subscription_type === 'free' ? 'plus' : user.subscription_type);
  const [dateValue, setDateValue] = useState(() => initialDate(user, planPick));
  const [dateTouched, setDateTouched] = useState(false); // the admin has picked or typed a date
  const [saving, setSaving] = useState(false);
  const [amountText, setAmountText] = useState(''); // "Amount received (Ks)": empty = let the server price it
  const amount = parseAmount(amountText);

  const pickPlan = (plan) => {
    setPlanPick(plan);
    setDateValue(initialDate(user, plan));
    setDateTouched(false);
  };

  const sameAsCurrent = user.subscription_type === planPick;
  const problem = dateProblem(dateValue);
  const todayInput = toLocalDateInput(new Date());
  // The end date the amount hint asks about: the custom date, once it is usable and the admin has changed it from the
  // pre-filled one. Before that the buttons above it decide the end date, so the hint stays neutral.
  const previewEnd = problem || dateValue === initialDate(user, planPick) ? null : parseLocalDate(dateValue, true).toISOString();

  // Saves the plan and reports it; the list reloads and the window closes.
  const savePlan = async (plan, expiresAt) => {
    if (amount.problem) return;
    setSaving(true);
    let response;
    try {
      const body = { subscription_type: plan, subscription_expires_at: expiresAt };
      if (amount.value !== null) body.amount_received_mmk = amount.value;
      response = await updateUserSubscription(token, user.id, body);
    } catch (err) {
      notify('error', errorMessage(err, 'Failed to update subscription'));
      setSaving(false);
      return;
    }
    notify('success', plan === 'free' ? `${user.name || user.email}: Free.` : `${user.name || user.email}: ${planLabel(plan)} until ${fmtDay(new Date(expiresAt))}${paymentNote(response?.payment, amount.value !== null)}.`);
    onListChanged();
    onClose();
  };

  const setPlanFor = (days) => savePlan(planPick, planExpiry(user, planPick, days));

  const applyCustomDate = () => {
    if (dateProblem(dateValue)) return;
    savePlan(planPick, parseLocalDate(dateValue, true).toISOString());
  };

  const downgrade = async () => {
    const ok = await askConfirm({
      title: 'Move to Free?',
      message: `Move ${who} to Free now? Their paid features stop at once.`,
      confirmLabel: 'Move to Free',
      tone: 'danger',
      errorText: 'Failed to update subscription',
      run: async () => { await updateUserSubscription(token, user.id, { subscription_type: 'free', subscription_expires_at: null }); },
    });
    if (!ok) return;
    notify('success', `${user.name || user.email}: Free.`);
    onListChanged();
    onClose();
  };

  const removeUser = async () => {
    const ok = await askConfirm({
      title: 'Delete this person?',
      message: `Delete ${who}? Their books, entries and chats are deleted. This can't be undone.`,
      confirmLabel: 'Delete',
      tone: 'danger',
      errorText: 'Failed to delete user',
      run: async () => { await deleteUser(token, user.id); },
    });
    if (!ok) return;
    notify('success', `${user.email} deleted.`);
    onDeleted();
  };

  return (
    <div className="fixed inset-0 bg-black/70 backdrop-blur-sm flex items-center justify-center z-50 animate-fadeIn p-4" onClick={onClose}>
      <div className="bg-gradient-to-br from-slate-800 to-slate-700 rounded-3xl p-6 md:p-10 max-w-xl w-full max-h-[90vh] overflow-y-auto border border-white/10 shadow-2xl animate-slideIn" onClick={(e) => e.stopPropagation()}>
        <div className="flex items-center gap-4 mb-8">
          <div className="w-16 h-16 bg-gradient-to-br from-blue-500 to-violet-500 rounded-2xl flex items-center justify-center text-2xl font-bold text-white shadow-lg flex-shrink-0">{(user.name || '?').charAt(0).toUpperCase()}</div>
          <div className="flex-1 min-w-0">
            <h2 className="text-2xl font-bold text-slate-100 mb-1 truncate">{user.name}</h2>
            <div className="text-sm text-slate-400 truncate">{user.email}</div>
          </div>
        </div>

        <div className="mb-8">
          <h3 className="text-xs font-bold text-slate-400 mb-4 uppercase tracking-wider">Subscription{writable ? ' Management' : ''}</h3>
          {user.subscription_type === 'free' ? (
            <div className="p-4 bg-slate-500/10 border border-slate-500/30 rounded-xl mb-4">
              <div className="flex items-center gap-2"><User size={18} className="text-slate-500" /><span className="text-sm font-semibold text-slate-400">Free User</span></div>
            </div>
          ) : (
            <div className={`p-4 border rounded-xl mb-4 ${user.subscription_type === 'pro' ? 'bg-violet-500/10 border-violet-500/30' : 'bg-amber-500/10 border-amber-500/30'}`}>
              <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1 mb-2">
                <div className="flex items-center gap-2">
                  <Crown size={18} className={user.subscription_type === 'pro' ? 'text-violet-400' : 'text-amber-500'} />
                  <span className={`text-sm font-semibold ${user.subscription_type === 'pro' ? 'text-violet-300' : 'text-amber-400'}`}>{planLabel(user.subscription_type)} {(user.effective_plan ?? user.subscription_type) === 'free' ? 'Expired' : 'Active'}</span>
                </div>
                {user.subscription_expires_at && <div className="text-xs text-slate-300/80">Expires: {new Date(user.subscription_expires_at).toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' })}</div>}
              </div>
              {user.subscription_expires_at && (
                <div className="text-xs text-slate-300/70">
                  {(user.effective_plan ?? user.subscription_type) === 'free'
                    ? 'Now on the Free plan'
                    : `${Math.max(0, Math.ceil((new Date(user.subscription_expires_at) - new Date()) / DAY_MS))} days remaining`}
                </div>
              )}
            </div>
          )}
          {writable && (
            <>
              <label className="block text-slate-300 text-sm font-semibold mb-2">Plan</label>
              <div className="grid grid-cols-3 gap-2 mb-4" role="group" aria-label="Plan">
                {PLANS.map((plan) => (
                  <button key={plan} onClick={() => pickPlan(plan)} aria-pressed={planPick === plan}
                    className={`p-3 rounded-xl border-2 text-sm font-semibold transition-all ${planPick === plan ? 'border-blue-500 bg-blue-500/10 text-blue-400' : 'border-slate-600/30 bg-slate-800/50 text-slate-400 hover:border-slate-500/50'}`}>
                    {planLabel(plan)}{user.subscription_type === plan ? ' (current)' : ''}
                  </button>
                ))}
              </div>
              {planPick === 'free' ? (
                <button disabled={user.subscription_type === 'free' || saving} onClick={downgrade}
                  className="w-full p-3.5 bg-slate-500/10 border border-slate-500/30 rounded-xl text-slate-400 text-sm font-semibold hover:bg-slate-500/20 transition-colors disabled:opacity-40 disabled:cursor-not-allowed">
                  {user.subscription_type === 'free' ? 'Already on Free' : 'Downgrade to Free'}
                </button>
              ) : (
                <>
                  <div className="mb-4">
                    <AmountReceivedField id={`amount-received-${user.id}`} token={token} userId={user.id} plan={planPick}
                      expiresAt={previewEnd} value={amountText} onChange={setAmountText} disabled={saving}
                      idleHint="Empty = the list price for the time you add." />
                  </div>
                  <label className="block text-slate-300 text-sm font-semibold mb-2">
                    {sameAsCurrent ? `Extend ${planLabel(planPick)} Period` : `Set to ${planLabel(planPick)} for`}
                  </label>
                  <div className="grid grid-cols-2 gap-2 mb-3">
                    {PLAN_DURATIONS.map((preset) => (
                      <button key={preset.days} onClick={() => setPlanFor(preset.days)} disabled={saving || !!amount.problem}
                        className="p-3 bg-gradient-to-br from-amber-500/20 to-orange-600/20 border border-amber-500/30 rounded-xl text-amber-400 text-sm font-semibold hover:from-amber-500/30 hover:to-orange-600/30 transition-all flex items-center justify-center gap-2 disabled:opacity-40 disabled:cursor-not-allowed">
                        {sameAsCurrent ? '+' : <Crown size={14} />}{preset.label}
                      </button>
                    ))}
                  </div>
                  <div className="p-4 bg-slate-900/40 rounded-xl border border-white/5 space-y-3">
                    <label className="block text-slate-300 text-sm font-semibold" htmlFor={`expire-date-${user.id}`}>{sameAsCurrent ? 'Or Set New Expiry Date' : `Or Set Custom ${planLabel(planPick)} Period`}</label>
                    <input type="date" id={`expire-date-${user.id}`} min={todayInput}
                      value={dateValue}
                      onChange={(e) => { setDateValue(e.target.value); setDateTouched(true); }}
                      className="w-full px-4 py-3 bg-slate-800/50 border border-slate-600/30 rounded-xl text-slate-100 text-sm outline-none focus:border-blue-500 focus:bg-slate-800/80 transition-all" />
                    {(dateTouched || dateValue) && problem &&<div role="alert" className="text-xs text-amber-400">{problem}</div>}
                    <button onClick={applyCustomDate} disabled={!!problem || !!amount.problem || saving} className="w-full p-3 bg-blue-500/15 border border-blue-500/30 rounded-xl text-blue-400 text-sm font-semibold hover:bg-blue-500/25 transition-colors flex items-center justify-center gap-2 disabled:opacity-40 disabled:cursor-not-allowed">
                      <Crown size={16} />{sameAsCurrent ? 'Update Expiry Date' : `Upgrade to ${planLabel(planPick)}`}
                    </button>
                  </div>
                </>
              )}
            </>
          )}
        </div>

        <PlanHistoryPanel key={`history-${user.id}`} token={token} user={user} />

        <UserActions key={`actions-${user.id}`} token={token} user={user} adminRole={adminRole} onChanged={onRefresh} />

        <UserUsagePanel key={user.id} token={token} user={user} writable={writable} />

        <div className="mb-8">
          <h3 className="text-xs font-bold text-slate-400 mb-4 uppercase tracking-wider">Statistics</h3>
          <div className="grid grid-cols-2 gap-4">
            {[
              { label: 'Transactions', value: fmtNum(user.total_transactions), icon: DollarSign },
              { label: 'Goals', value: fmtNum(user.total_goals), icon: Target },
              { label: 'Currency', value: String(user.default_currency || '—').toUpperCase(), icon: DollarSign },
              { label: 'Devices', value: fmtNum(user.device_count), icon: Smartphone },
              { label: 'Joined', value: user.created_at ? new Date(user.created_at).toLocaleDateString('en-US', { month: 'short', year: 'numeric' }) : '—', icon: Calendar },
            ].map((stat) => (
              <div key={stat.label} className="p-4 bg-slate-900/40 rounded-xl border border-white/5">
                <div className="flex items-center gap-2 mb-2"><stat.icon size={16} className="text-slate-500" /><div className="text-[13px] text-slate-500 truncate">{stat.label}</div></div>
                <div className="text-lg md:text-xl font-bold text-slate-100 truncate">{stat.value}</div>
              </div>
            ))}
          </div>
          {(user.devices || []).length > 0 && (
            <div className="mt-4 rounded-xl border border-white/5 divide-y divide-white/5">
              {user.devices.map((dev, i) => (
                <div key={i} className="flex items-center justify-between gap-3 px-4 py-3 text-[13px]">
                  <span className="text-slate-400">Added {new Date(dev.created_at).toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' })}</span>
                  <span className="text-slate-500">Last seen {new Date(dev.last_seen_at).toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' })}</span>
                </div>
              ))}
            </div>
          )}
        </div>

        {isSuper && (
          <div>
            <h3 className="text-xs font-bold text-slate-400 mb-4 uppercase tracking-wider">Danger Zone</h3>
            <button onClick={removeUser} className="w-full p-3.5 bg-red-500/10 border border-red-500/30 rounded-xl text-red-400 text-sm font-semibold flex items-center justify-center gap-2 hover:bg-red-500/20 transition-colors">
              <Trash2 size={16} />Delete User Account
            </button>
          </div>
        )}

        <button onClick={onClose} className="w-full p-3.5 bg-slate-500/20 border border-slate-500/30 rounded-xl text-slate-400 text-sm font-semibold mt-4 hover:bg-slate-500/30 transition-colors">Close</button>
      </div>
    </div>
  );
};

export default UserDetail;

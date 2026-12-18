import { useState, useEffect, useCallback, useMemo } from 'react';
import { ChevronRight, KeyRound, LogOut, RefreshCw, Save, Send, Ban, CheckCircle, Mail, Trash2 } from 'lucide-react';
import useUserActions from './UserActions';
import {
  apiRequest, errorMessage, canWrite, isSuperAdmin, parseLocalDate, toLocalDateInput, getUserPlanHistory, getUserUsage, resetUserUsage, parseAmount, paymentNote,
} from './api';
import { PLANS, PLAN_TONE, planLabel, featureLabel } from './planLabels';
import { AmountReceivedField, ConfirmDialog, useConfirm, useNotify } from './ui';
import {
  Badge, Button, Card, DataTable, ErrorState, SelectField, Segmented, Skeleton, TextField, cx,
} from './kit';

const enc = encodeURIComponent;
const DAY_MS = 24 * 60 * 60 * 1000;
const PLAN_DURATIONS = [{ label: '1 Month', days: 30 }, { label: '3 Months', days: 90 }, { label: '6 Months', days: 180 }, { label: '1 Year', days: 365 }];

const fmtNum = (v) => (Number(v) || 0).toLocaleString();
const fmtUsd = (v) => `$${(Number(v) || 0).toFixed(4)}`;
const fmtDay = (d) => d.toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' });
const fmtUs = (iso) => new Date(iso).toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' });
const fmtWhen = (iso) => (iso ? new Date(iso).toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' }) : '');

const initials = (name) => {
  const parts = String(name || '').trim().split(/\s+/).filter(Boolean);
  if (parts.length === 0) return '?';
  return (parts.length === 1 ? parts[0].slice(0, 2) : parts[0][0] + parts[1][0]).toUpperCase();
};

const updateUserSubscription = (token, userId, data) =>
  apiRequest(`/api/admin/users/${enc(userId)}/subscription`, { token, method: 'PUT', body: data });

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
// `onTop` says the days are added to time they already have.
const planExpiry = (user, plan, days) => {
  const now = Date.now();
  const cur = user.subscription_expires_at ? new Date(user.subscription_expires_at).getTime() : NaN;
  const onTrial = user.trial_ends_at ? new Date(user.trial_ends_at).getTime() > now : false;
  const onTop = !onTrial && user.subscription_type === plan && Number.isFinite(cur) && cur > now;
  return { iso: new Date((onTop ? cur : now) + days * DAY_MS).toISOString(), onTop };
};

const initialDate = (user, plan) =>
  (user.subscription_type === plan && user.subscription_expires_at ? toLocalDateInput(new Date(user.subscription_expires_at)) : '');

const Bar = ({ pct, label, warn }) => (
  <div role="img" aria-label={label} className="h-1.5 rounded-[3px] bg-track overflow-hidden">
    <div className={cx('h-full rounded-[3px]', warn ? 'bg-gold' : 'bg-chart-1')} style={{ width: `${Math.max(0, Math.min(100, pct))}%` }} />
  </div>
);

// ─── AI usage ─────────────────────────────────────────────────────────────────
const UsageCard = ({ token, user, writable }) => {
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

  const cap = Number(usage?.cost_cap_usd) || 0;
  const spend = Number(usage?.month_spend_usd) || 0;

  return (
    <Card
      title="AI usage"
      actions={writable && usage && (
        <Button size="sm" icon={RefreshCw} onClick={() => setConfirming(true)} disabled={resetting}>Reset usage</Button>
      )}
    >
      {loading && !usage && (
        <div aria-busy="true" aria-label="Loading usage" className="flex flex-col gap-3">
          <Skeleton className="h-12 w-full" />
          <Skeleton className="h-3 w-2/3" />
          <Skeleton className="h-3 w-1/2" />
        </div>
      )}

      {error && <ErrorState title={error} onRetry={() => { setLoading(true); load(); }} />}

      {usage && (
        <>
          <div className="flex flex-wrap items-center gap-2 text-sm">
            <span className="text-muted">Plan now</span>
            <Badge tone={PLAN_TONE[usage.plan] ?? 'blue'}>{planLabel(usage.plan)}</Badge>
            {usage.plan !== user.subscription_type && (
              <span className="text-xs text-muted">({planLabel(user.subscription_type)} has ended)</span>
            )}
            {usage.cost_cap_reached && <Badge tone="red">Cost cap reached</Badge>}
          </div>

          <div className="flex flex-wrap items-center gap-x-3 gap-y-2 px-4 py-3.5 rounded-xl bg-jade-container text-jade-deep">
            <span className="text-sm font-semibold">AI spend this month</span>
            <span className="text-[22px] font-extrabold tabular-nums">{fmtUsd(usage.month_spend_usd)}</span>
            <span className="text-[13px]">of a {fmtUsd(usage.cost_cap_usd)} cap</span>
            <div className="flex-1 basis-[160px] h-1.5 rounded-[3px] bg-jade/20">
              <div className="h-full rounded-[3px] bg-jade" style={{ width: `${cap > 0 ? Math.min(100, (spend / cap) * 100) : 0}%` }} />
            </div>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-x-[18px] gap-y-4">
            {Object.entries(usage.features).map(([feature, u]) => {
              const counted = u.mode === 'counted';
              const atLimit = counted && u.used >= u.limit;
              return (
                <div key={feature} className="flex flex-col gap-1.5 min-w-0">
                  <div className="flex justify-between gap-2 text-sm">
                    <span className="font-semibold text-ink truncate">{featureLabel(feature)}</span>
                    {counted ? (
                      <span className="text-body tabular-nums whitespace-nowrap"><b className={atLimit ? 'text-gold' : 'text-ink'}>{fmtNum(u.used)}</b> of {fmtNum(u.limit)} this {u.period}</span>
                    ) : (
                      <span className={cx('whitespace-nowrap', u.mode === 'locked' ? 'text-muted' : 'text-body')}>{u.mode === 'included' ? 'Included' : 'Locked'}</span>
                    )}
                  </div>
                  {counted && <Bar pct={u.limit > 0 ? (u.used / u.limit) * 100 : 100} warn={atLimit} label={`${featureLabel(feature)}: ${fmtNum(u.used)} of ${fmtNum(u.limit)}`} />}
                </div>
              );
            })}
          </div>
        </>
      )}

      {resetError && <div role="alert" className="text-xs text-red break-words">{resetError}</div>}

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
    </Card>
  );
};

// ─── Plan history ─────────────────────────────────────────────────────────────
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

const PlanHistory = ({ token, user }) => {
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
    <div className="flex flex-col gap-3">
      <h3 className="m-0 text-sm font-bold text-ink">Plan history</h3>

      {loading && !items && (
        <div aria-busy="true" aria-label="Loading plan history" className="flex flex-col gap-2">
          <Skeleton className="h-3 w-full" />
          <Skeleton className="h-3 w-4/5" />
        </div>
      )}

      {error && <ErrorState title={error} onRetry={() => { setLoading(true); load(); }} />}

      {items && items.length === 0 && <div className="text-sm text-muted">No paid plans yet.</div>}

      {items && items.length > 0 && (
        <DataTable minWidth={520} aria-label="Plan history">
          <thead>
            <tr>
              <th scope="col">Plan</th>
              <th scope="col">Dates</th>
              <th scope="col">Started</th>
              <th scope="col">Ended</th>
            </tr>
          </thead>
          <tbody>
            {items.map((p) => {
              const line = historyLine(p);
              return (
                <tr key={p.id}>
                  <td><Badge tone={PLAN_TONE[p.plan] ?? 'blue'}>{planLabel(p.plan)}</Badge></td>
                  <td className="whitespace-nowrap">{line.dates}</td>
                  <td>{line.start}{p.granted_by ? ` by ${adminName(p.granted_by)}` : ''}</td>
                  <td>{line.end}{p.ended_by ? ` by ${adminName(p.ended_by)}` : ''}</td>
                </tr>
              );
            })}
          </tbody>
        </DataTable>
      )}
    </div>
  );
};

// ─── The page ─────────────────────────────────────────────────────────────────
/**
 * One person's page (shown in the Users tab): plan controls, usage, devices, account actions and delete.
 * The Dashboard owns the person (`user`) and the list; this reports back through `onClose` (back to the list),
 * `onListChanged` (reload the list), `onRefresh` (re-read this person; rejects on failure) and `onDeleted`.
 */
const UserDetail = ({ token, user, adminRole, backLabel = 'Users', onClose, onListChanged, onRefresh, onDeleted }) => {
  const writable = canWrite(adminRole);
  const isSuper = isSuperAdmin(adminRole);
  const askConfirm = useConfirm();
  const notify = useNotify();
  const who = `${user.name || user.email} (${user.email})`;
  const detailLoaded = user.suspension !== undefined;

  const actions = useUserActions({ token, user, onChanged: onRefresh, onDeleted });
  const { suspension, profile } = actions;

  // The plan chosen in the picker; the page is re-created for each person (keyed by id), so this starts fresh.
  const [planPick, setPlanPick] = useState(user.subscription_type === 'free' ? 'plus' : user.subscription_type);
  const [dateValue, setDateValue] = useState(() => initialDate(user, planPick));
  const [dateTouched, setDateTouched] = useState(false); // the admin has picked or typed a date
  const [durationPick, setDurationPick] = useState(null); // days of the chosen preset
  const [saving, setSaving] = useState(false);
  const [amountText, setAmountText] = useState(''); // "Amount received (Ks)": empty = let the server price it
  const amount = parseAmount(amountText);

  const pickPlan = (plan) => {
    setPlanPick(plan);
    setDateValue(initialDate(user, plan));
    setDateTouched(false);
    setDurationPick(null);
  };

  const pickDuration = (days) => {
    setDurationPick(days);
    setDateValue(initialDate(user, planPick));
    setDateTouched(false);
  };

  const sameAsCurrent = user.subscription_type === planPick;
  const problem = dateProblem(dateValue);
  const todayInput = toLocalDateInput(new Date());
  const preset = PLAN_DURATIONS.find((d) => d.days === durationPick) || null;
  // The end date a chosen preset gives (counted once per choice, so the amount hint below isn't re-asked on every render).
  const presetEnd = useMemo(
    () => (durationPick ? planExpiry(user, planPick, durationPick) : null),
    [user, planPick, durationPick],
  );
  // The custom date, once it is usable and the admin has changed it from the pre-filled one.
  const customEnd = !durationPick && !problem && dateValue !== initialDate(user, planPick) ? parseLocalDate(dateValue, true).toISOString() : null;
  const previewEnd = presetEnd ? presetEnd.iso : customEnd;
  // What the main button would apply: the preset, else the custom date.
  const applyEnd = presetEnd ? presetEnd.iso : (!problem ? parseLocalDate(dateValue, true).toISOString() : null);

  // Saves the plan and reports it; the list reloads and the page closes.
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

  const applyPlan = () => { if (applyEnd) savePlan(planPick, applyEnd); };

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

  const effective = user.effective_plan ?? user.subscription_type;
  const expired = user.subscription_type !== 'free' && effective === 'free';
  const planSubtitle = user.subscription_type === 'free'
    ? 'Free user'
    : [
      user.subscription_expires_at && `Expires ${fmtUs(user.subscription_expires_at)}`,
      user.subscription_expires_at && (expired
        ? 'Now on the Free plan'
        : `${Math.max(0, Math.ceil((new Date(user.subscription_expires_at) - new Date()) / DAY_MS))} days remaining`),
    ].filter(Boolean).join(' · ');

  const joinedAt = user.created_at ? new Date(user.created_at) : null;
  const stats = [
    { label: 'Transactions', value: fmtNum(user.total_transactions) },
    { label: 'Goals', value: fmtNum(user.total_goals) },
    { label: 'Currency', value: String(user.default_currency || '—').toUpperCase() },
    { label: 'Devices', value: fmtNum(user.device_count) },
    {
      label: 'Joined',
      value: joinedAt ? joinedAt.toLocaleDateString('en-US', { day: 'numeric', month: 'short' }) : '—',
      note: joinedAt ? String(joinedAt.getFullYear()) : null,
    },
  ];

  const canAct = writable && detailLoaded;
  const devices = user.devices || [];

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-col gap-4">
        <nav aria-label="Breadcrumb" className="flex items-center gap-1.5 text-[13px] font-semibold text-muted min-w-0">
          <button type="button" onClick={onClose}
            className="bg-transparent border-0 p-0 font-semibold text-jade cursor-pointer hover:underline focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-jade rounded">
            {backLabel}
          </button>
          <ChevronRight size={14} aria-hidden="true" className="flex-shrink-0" />
          <span className="text-ink truncate" aria-current="page">{user.name || user.email}</span>
        </nav>

        <header className="flex flex-wrap items-center justify-between gap-4">
          <div className="flex items-center gap-4 min-w-0">
            <span aria-hidden="true" className="flex-shrink-0 w-16 h-16 rounded-full bg-jade-container text-jade inline-flex items-center justify-center text-[21px] font-extrabold">
              {initials(user.name)}
            </span>
            <div className="flex flex-col gap-1.5 min-w-0">
              <h1 className="m-0 text-[22px] md:text-[28px] leading-tight font-extrabold tracking-[-0.4px] text-ink break-words">{user.name}</h1>
              <div className="flex flex-wrap items-center gap-2 text-sm text-muted min-w-0">
                <span className="break-all">{user.email}</span>
                <Badge tone={PLAN_TONE[effective] ?? 'blue'}>{planLabel(effective)}</Badge>
                {(suspension || (!detailLoaded && user.suspended)) && <Badge tone="red">Suspended</Badge>}
              </div>
            </div>
          </div>

          {canAct && (
            <div className="flex flex-wrap gap-2">
              <Button icon={Send} onClick={actions.openMessage} disabled={!!suspension}>Send message</Button>
              <Button icon={KeyRound} onClick={actions.doResetCode} disabled={!!suspension}>Send reset code</Button>
            </div>
          )}
        </header>

        {suspension ? (
          <div className="px-4 py-3.5 rounded-[14px] bg-red-container text-red-deep text-sm flex flex-col gap-1 min-w-0">
            <div className="font-bold flex items-center gap-2"><Ban size={16} aria-hidden="true" />Suspended</div>
            <div className="break-words">Reason: {suspension.reason}</div>
            <div className="text-xs">{fmtWhen(suspension.at)}{suspension.by_email ? ` by ${suspension.by_email}` : ''}</div>
          </div>
        ) : (
          detailLoaded
            ? <div className="text-[13px] text-muted">Not suspended.</div>
            : user.suspended && <div className="text-[13px] text-red">Suspended (loading details…)</div>
        )}
        {canAct && suspension && (
          <div className="text-xs text-muted flex flex-col gap-0.5">
            <span>Suspended people get no reset codes.</span>
            <span>Suspended people get no messages.</span>
          </div>
        )}
      </div>

      <Card>
        <div className="grid gap-3 [grid-template-columns:repeat(auto-fit,minmax(110px,1fr))]">
          {stats.map((s) => (
            <div key={s.label} className="flex flex-col gap-1 min-w-0">
              <div className="text-[13px] font-semibold text-body">{s.label}</div>
              <div className="text-[28px] leading-tight font-extrabold tracking-[-0.5px] text-ink tabular-nums break-words">{s.value}</div>
              {s.note && <div className="text-[13px] font-medium text-muted">{s.note}</div>}
            </div>
          ))}
        </div>
      </Card>

      <div className="flex flex-wrap gap-4 items-start">
        <div className="flex-[2_1_520px] min-w-0 flex flex-col gap-4">
          <Card
            title="Plan"
            actions={<Badge tone={PLAN_TONE[effective] ?? 'blue'}>{user.subscription_type === 'free' ? 'Free user' : `${planLabel(user.subscription_type)} ${expired ? 'Expired' : 'Active'}`}</Badge>}
          >
            {planSubtitle && <p className="m-0 -mt-2 text-[13px] text-muted">{planSubtitle}</p>}

            {writable && (
              <div className="flex flex-col gap-3 p-4 rounded-xl bg-page border border-line-soft">
                <div className="text-[13px] font-bold text-body">Subscription management</div>
                <Segmented
                  label="Plan"
                  options={PLANS.map((plan) => ({ value: plan, label: `${planLabel(plan)}${user.subscription_type === plan ? ' (current)' : ''}` }))}
                  value={planPick}
                  onChange={pickPlan}
                />

                {planPick === 'free' ? (
                  <div>
                    <Button variant="danger" onClick={downgrade} disabled={user.subscription_type === 'free' || saving}>
                      {user.subscription_type === 'free' ? 'Already on Free' : 'Downgrade to Free'}
                    </Button>
                  </div>
                ) : (
                  <>
                    <AmountReceivedField id={`amount-received-${user.id}`} token={token} userId={user.id} plan={planPick}
                      expiresAt={previewEnd} value={amountText} onChange={setAmountText} disabled={saving}
                      idleHint="Empty = the list price for the time you add." />

                    <div className="flex flex-col gap-1.5">
                      <span className="text-xs font-bold text-body">{sameAsCurrent ? `Extend ${planLabel(planPick)} period` : `Set to ${planLabel(planPick)} for`}</span>
                      <div className="flex flex-wrap gap-1.5" role="group" aria-label="Length">
                        {PLAN_DURATIONS.map((d) => {
                          const on = durationPick === d.days;
                          return (
                            <button key={d.days} type="button" aria-pressed={on} onClick={() => pickDuration(d.days)} disabled={saving}
                              className={cx(
                                'h-8 px-3 rounded-lg border text-[13px] font-semibold whitespace-nowrap cursor-pointer transition-colors disabled:opacity-60',
                                'focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-jade',
                                on ? 'bg-jade-fill border-jade-fill text-on-jade' : 'bg-card border-outline text-ink hover:bg-hover',
                              )}>
                              {sameAsCurrent ? '+' : ''}{d.label}
                            </button>
                          );
                        })}
                      </div>
                    </div>

                    <TextField
                      id={`expire-date-${user.id}`}
                      type="date"
                      min={todayInput}
                      label={sameAsCurrent ? 'Or set a new expiry date' : `Or set a custom ${planLabel(planPick)} period`}
                      value={dateValue}
                      onChange={(e) => { setDateValue(e.target.value); setDateTouched(true); setDurationPick(null); }}
                      error={!durationPick && (dateTouched || dateValue) && problem ? problem : undefined}
                    />

                    <div className="flex flex-wrap items-center gap-3">
                      <p className="m-0 text-[13px] text-muted font-medium leading-normal min-w-0 break-words">
                        {applyEnd && (
                          <>New end date: <b className="text-ink">{fmtDay(new Date(applyEnd))}</b>{presetEnd?.onTop ? ' (added on top of the current plan)' : ''}</>
                        )}
                      </p>
                      <span className="flex-1" />
                      <Button variant="primary" onClick={applyPlan} busy={saving} disabled={!applyEnd || !!amount.problem}>
                        {preset
                          ? (sameAsCurrent ? `Extend ${planLabel(planPick)} by ${preset.label.toLowerCase()}` : `Give ${planLabel(planPick)} for ${preset.label.toLowerCase()}`)
                          : (sameAsCurrent ? 'Update expiry date' : `Upgrade to ${planLabel(planPick)}`)}
                      </Button>
                    </div>
                  </>
                )}
              </div>
            )}

            <PlanHistory key={`history-${user.id}`} token={token} user={user} />
          </Card>

          <UsageCard key={`usage-${user.id}`} token={token} user={user} writable={writable} />
        </div>

        <div className="flex-[1_1_300px] min-w-0 flex flex-col gap-4">
          <Card
            title="Devices"
            actions={canAct && <Button size="sm" icon={LogOut} onClick={actions.doSignOut}>Sign out everywhere</Button>}
          >
            <p className="m-0 -mt-2 text-[13px] text-muted">{fmtNum(user.device_count)} {user.device_count === 1 ? 'device' : 'devices'}</p>
            {devices.length > 0 && (
              <ul className="list-none m-0 p-0 flex flex-col -mt-2">
                {devices.map((dev, i) => (
                  <li key={i} className="flex flex-wrap items-center justify-between gap-x-3 gap-y-0.5 py-2.5 border-b border-line-soft last:border-b-0 text-[13px]">
                    <span className="font-semibold text-ink">Added {fmtUs(dev.created_at)}</span>
                    <span className="text-muted">Last seen {fmtUs(dev.last_seen_at)}</span>
                  </li>
                ))}
              </ul>
            )}
          </Card>

          {canAct && (
            <Card title="Account details">
              <TextField label="Name" value={profile.name} onChange={(e) => profile.setName(e.target.value)} maxLength={100}
                error={profile.nameInvalid ? 'A name needs at least 2 characters.' : undefined} />
              <SelectField label="Default currency" value={profile.currency} onChange={(e) => profile.setCurrency(e.target.value)}>
                {profile.currencyOptions.map((c) => (
                  <option key={c.code} value={c.code}>{c.name ? `${c.code.toUpperCase()} — ${c.name}` : c.code.toUpperCase()}</option>
                ))}
              </SelectField>
              {isSuper && (
                <div className="flex flex-col gap-1.5 min-w-0">
                  <span className="text-xs font-bold text-body">Sign-in email</span>
                  <div className="flex flex-wrap items-center gap-2 min-w-0">
                    <span className="text-sm text-ink break-all min-w-0 flex-1 basis-[160px]">{user.email}</span>
                    <Button size="sm" icon={Mail} onClick={actions.openEmail}>Correct sign-in email</Button>
                  </div>
                </div>
              )}
              <div className="flex justify-end">
                <Button variant="primary" size="sm" icon={Save} onClick={profile.save} disabled={!profile.changed || profile.nameInvalid}>Save changes</Button>
              </div>
            </Card>
          )}

          {(canAct || isSuper) && (
            <section className="border border-red-line rounded-2xl p-5 flex flex-col gap-3.5 bg-card min-w-0 box-border">
              <h2 className="m-0 text-base font-bold text-red">Danger zone</h2>
              {canAct && (
                <div className="flex flex-wrap items-center gap-3 min-w-0">
                  <div className="flex flex-col gap-0.5 min-w-0 flex-1 basis-[180px]">
                    <span className="font-semibold text-ink text-sm">{suspension ? 'Unsuspend account' : 'Suspend account'}</span>
                    <span className="text-xs text-muted">{suspension ? 'They can sign in again.' : 'Blocks sign-in, messages and reset codes.'}</span>
                  </div>
                  {suspension ? (
                    <Button size="sm" icon={CheckCircle} onClick={actions.doUnsuspend}>Unsuspend</Button>
                  ) : (
                    <Button size="sm" icon={Ban} onClick={actions.openSuspend} className="!text-red !border-red-line">Suspend</Button>
                  )}
                </div>
              )}
              {canAct && isSuper && <div className="border-t border-line-soft" />}
              {isSuper && (
                <div className="flex flex-wrap items-center gap-3 min-w-0">
                  <div className="flex flex-col gap-0.5 min-w-0 flex-1 basis-[180px]">
                    <span className="font-semibold text-ink text-sm">Delete user account</span>
                    <span className="text-xs text-muted">Their books, entries and chats are deleted. This can&apos;t be undone.</span>
                  </div>
                  <Button size="sm" variant="danger" icon={Trash2} onClick={actions.openDelete}>Delete</Button>
                </div>
              )}
            </section>
          )}
        </div>
      </div>

      {actions.modals}
    </div>
  );
};

export default UserDetail;

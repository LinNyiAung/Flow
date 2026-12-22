import { lazy, Suspense, useState, useEffect, useCallback, useMemo } from 'react';
import { CalendarPlus, ChevronRight, Copy, KeyRound, LogOut, RefreshCw, Save, Send, Ban, CheckCircle, Mail, Smartphone, Trash2 } from 'lucide-react';
import useUserActions from './UserActions';
import {
  apiRequest, errorMessage, canWrite, isSuperAdmin, parseLocalDate, toLocalDateInput, getUserPlanHistory, parseAmount, paymentNote,
} from './api';
import { PLAN_TONE, planLabel } from './planLabels';
import { AmountReceivedField, ConfirmDialog, useConfirm, useNotify } from './ui';
import {
  Badge, Button, Card, DataTable, ErrorState, IconButton, SelectField, Segmented, Skeleton, TextField, cx,
} from './kit';
import { fmtCount } from './numbers';
import { familyRefText, roleWord } from './familyBooksShared';
import { personInitials, tagTone, trialRunning } from './people';
import { fmtDay, fmtLongDay, fmtRelativeDay, fmtTime, fmtWhen } from './yangonTime';
import {
  activeText, currencyLabel, joinedParts, languageName, periodLength, planSubtitle,
} from './usersHelpers';

// The pop-ups and the three new cards load when first needed, so the main bundle stays under 500 kB.
const UsageCard = lazy(() => import('./UsageCard'));
const UserFixCard = lazy(() => import('./UserFixCard'));
const UserNotesCard = lazy(() => import('./UserNotesCard'));
const UserSignInCard = lazy(() => import('./UserSignInCard'));
const TagPicker = lazy(() => import('./TagPicker'));
const TrialDaysDialog = lazy(() => import('./TrialDaysDialog'));

const enc = encodeURIComponent;
const DAY_MS = 24 * 60 * 60 * 1000;
const PICKABLE_PLANS = ['plus', 'pro'];   // the "Give a plan" picker; moving someone to Free is its own button
const PLAN_DURATIONS = [{ label: '1 month', days: 30 }, { label: '3 months', days: 90 }, { label: '6 months', days: 180 }, { label: '1 year', days: 365 }];

const fmtNum = fmtCount;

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

// ─── Plan history ─────────────────────────────────────────────────────────────
const START_LABEL = { trial: 'Trial', admin: 'Set by admin', request: 'Upgrade request', migrated: 'Before history' };
const END_LABEL = { expired: 'Expired', replaced: 'Replaced', ended_by_admin: 'Ended by admin' };

/** "name", else the e-mail, else "a removed admin" (the admin has been deleted). */
const adminName = (a) => a.name || a.email || 'a removed admin';

// One history row: When (start), Length, By (who gave it), Note (how it began) and, under the note, how it ended.
const historyLine = (p) => {
  const note = START_LABEL[p.source] || p.source;
  const end = p.current ? 'Current' : (END_LABEL[p.end_reason] || p.end_reason);
  return {
    when: fmtDay(p.starts_at),
    length: periodLength(p.starts_at, p.ended_at || p.ends_at),
    by: p.granted_by ? adminName(p.granted_by) : '—',
    note,
    end: `${end}${p.ended_by ? ` by ${adminName(p.ended_by)}` : ''}`,
  };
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
        <DataTable minWidth={560} aria-label="Plan history">
          <thead>
            <tr>
              <th scope="col">When</th>
              <th scope="col">Plan</th>
              <th scope="col">Length</th>
              <th scope="col">By</th>
              <th scope="col">Note</th>
            </tr>
          </thead>
          <tbody>
            {items.map((p) => {
              const line = historyLine(p);
              return (
                <tr key={p.id}>
                  <td className="whitespace-nowrap">{line.when}</td>
                  <td><Badge tone={PLAN_TONE[p.plan] ?? 'blue'}>{planLabel(p.plan)}</Badge></td>
                  <td className="whitespace-nowrap">{line.length}</td>
                  <td>{line.by}</td>
                  <td>
                    {line.note}
                    <div className="text-xs text-muted">{line.end}</div>
                  </td>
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
const UserDetail = ({ token, user, adminRole, backLabel = 'Users', onClose, onListChanged, onRefresh, onDeleted, onOpenFamily }) => {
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
  const [tagging, setTagging] = useState(false);       // the tag picker is open
  const [trialDialog, setTrialDialog] = useState(false); // the "Give more trial days" pop-up is open
  const tags = user.tags || [];
  const onTrial = trialRunning(user.trial_ends_at);

  const copyEmail = async () => {
    try {
      await navigator.clipboard.writeText(user.email);
      notify('success', 'Email copied.');
    } catch {
      notify('error', 'Could not copy the email. Select it and copy it by hand.');
    }
  };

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
    notify('success', plan === 'free' ? `${user.name || user.email}: Free.` : `${user.name || user.email}: ${planLabel(plan)} until ${fmtDay(expiresAt)}${paymentNote(response?.payment, amount.value !== null)}.`);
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
  const subtitle = planSubtitle(user, planLabel);

  const joined = joinedParts(user.created_at);
  const budgets = detailLoaded ? fmtNum(user.total_budgets) : '—';   // only the person's own detail has the budget count
  const stats = [
    { label: 'Transactions', value: fmtNum(user.total_transactions) },
    { label: 'Budgets', value: budgets },
    { label: 'Goals', value: fmtNum(user.total_goals) },
    { label: 'Devices', value: fmtNum(user.device_count) },
    // The later of their last entry and their last chat, so it is named "Last active".
    { label: 'Last active', value: fmtRelativeDay(user.last_active), note: user.last_active ? fmtTime(user.last_active) : null },
    { label: 'Joined', value: joined.value, note: joined.note },
  ];

  const canAct = writable && detailLoaded;
  const devices = user.devices || [];
  const active = activeText(user.last_active);
  const currencyName = (() => {
    const c = profile.currencyOptions.find((o) => o.code === (user.default_currency || 'usd'));
    return c ? currencyLabel(c) : String(user.default_currency || '—').toUpperCase();
  })();
  const accountRows = [
    ['Transactions', fmtNum(user.total_transactions)],
    ['Budgets', budgets],
    ['Goals', fmtNum(user.total_goals)],
    ['Last active', fmtWhen(user.last_active)],
    ['Currency', currencyName],
    ['Joined', fmtDay(user.created_at)],
    ['Account', suspension || (!detailLoaded && user.suspended) ? 'Suspended' : 'Not suspended'],
  ];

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
              {personInitials(user.name, user.email)}
            </span>
            <div className="flex flex-col gap-1.5 min-w-0">
              <h1 className="m-0 text-[22px] md:text-[28px] leading-tight font-extrabold tracking-[-0.4px] text-ink break-words">{user.name}</h1>
              <div className="flex flex-wrap items-center gap-2 text-sm text-muted min-w-0">
                <span className="break-all">{user.email}</span>
                {writable && <IconButton label="Copy email" icon={Copy} size="sm" onClick={copyEmail} />}
                <Badge tone={PLAN_TONE[effective] ?? 'blue'}>{planLabel(effective)}</Badge>
                {user.language && <Badge tone="grey">{languageName(user.language)}</Badge>}
                {active && (
                  <Badge tone={active === 'Active today' ? 'jade' : 'grey'}>
                    {active === 'Active today' && <span aria-hidden="true" className="w-1.5 h-1.5 rounded-full bg-jade" />}
                    {active}
                  </Badge>
                )}
                {(suspension || (!detailLoaded && user.suspended)) && <Badge tone="red">Suspended</Badge>}
              </div>
              {user.family && (
                <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-sm text-muted min-w-0">
                  <span className="break-words min-w-0">{user.family.name} &middot; {roleWord(user.family.role)} &middot; {familyRefText(user.family)}</span>
                  {onOpenFamily && (
                    <button type="button" onClick={() => onOpenFamily(user.family.id)}
                      className="bg-transparent border-0 p-0 text-[13px] font-bold text-jade cursor-pointer hover:underline focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-jade rounded">
                      Open in Family books
                    </button>
                  )}
                </div>
              )}
              {(tags.length > 0 || canAct) && (
                <div className="flex flex-wrap items-center gap-2 min-w-0" aria-label="Tags">
                  {tags.map((t) => <Badge key={t.id} tone={tagTone(t.tone)}>{t.name}</Badge>)}
                  {canAct && (
                    <button type="button" onClick={() => setTagging(true)}
                      className="h-[22px] px-2 rounded-lg border border-dashed border-outline bg-transparent text-xs font-bold text-muted cursor-pointer hover:bg-hover hover:text-ink focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-jade">
                      + Add tag
                    </button>
                  )}
                </div>
              )}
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
          !detailLoaded && user.suspended && <div className="text-[13px] text-red">Suspended (loading details…)</div>
        )}
        {canAct && suspension && (
          <div className="text-xs text-muted flex flex-col gap-0.5">
            <span>Suspended people get no reset codes.</span>
            <span>Suspended people get no messages.</span>
          </div>
        )}
      </div>

      {writable && (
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
      )}

      <div className="flex flex-wrap gap-4 items-start">
        <div className="flex-[2_1_520px] min-w-0 flex flex-col gap-4">
          <Card
            title="Plan"
            subtitle={subtitle}
            actions={(
              <>
                {canAct && onTrial && (
                  <Button size="sm" icon={CalendarPlus} onClick={() => setTrialDialog(true)}>Give more trial days</Button>
                )}
                <Badge tone={PLAN_TONE[effective] ?? 'blue'}>{user.subscription_type === 'free' ? 'Free user' : `${planLabel(user.subscription_type)} ${expired ? 'Expired' : 'Active'}`}</Badge>
              </>
            )}
          >
            {writable && (
              <div className="flex flex-col gap-3 p-4 rounded-xl bg-page border border-line-soft">
                <div className="text-[13px] font-bold text-body">Give a plan</div>
                <Segmented
                  label="Plan"
                  options={PICKABLE_PLANS.map((plan) => ({ value: plan, label: planLabel(plan) }))}
                  value={planPick}
                  onChange={pickPlan}
                />

                  <>
                    <AmountReceivedField id={`amount-received-${user.id}`} token={token} userId={user.id} plan={planPick}
                      expiresAt={previewEnd} value={amountText} onChange={setAmountText} disabled={saving}
                      idleHint="Empty = the list price for the time you add." />

                    <div className="flex flex-col gap-1.5">
                      <div className="flex flex-wrap gap-1.5" role="group" aria-label={sameAsCurrent ? `Extend ${planLabel(planPick)} by` : `Set to ${planLabel(planPick)} for`}>
                        {PLAN_DURATIONS.map((d) => {
                          const on = durationPick === d.days;
                          return (
                            <button key={d.days} type="button" aria-pressed={on} onClick={() => pickDuration(d.days)} disabled={saving}
                              className={cx(
                                'h-8 px-3 rounded-lg border text-[13px] font-semibold whitespace-nowrap cursor-pointer transition-colors disabled:opacity-60',
                                'focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-jade',
                                on ? 'bg-jade-fill border-jade-fill text-on-jade' : 'bg-card border-outline text-ink hover:bg-hover',
                              )}>
                              {d.label}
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
                          <>New end date: <b className="text-ink">{fmtLongDay(applyEnd)}</b>{presetEnd?.onTop ? ' (added on top of the current plan)' : ''}</>
                        )}
                      </p>
                      <span className="flex-1" />
                      {user.subscription_type !== 'free' && (
                        <Button size="sm" onClick={downgrade} disabled={saving} className="!text-red !border-red-line">Downgrade to Free</Button>
                      )}
                      <Button variant="primary" onClick={applyPlan} busy={saving} disabled={!applyEnd || !!amount.problem}>
                        {preset
                          ? (presetEnd?.onTop ? `Extend ${planLabel(planPick)} by ${preset.label}` : `Give ${planLabel(planPick)} for ${preset.label}`)
                          : (sameAsCurrent ? 'Update expiry date' : `Upgrade to ${planLabel(planPick)}`)}
                      </Button>
                    </div>
                  </>
              </div>
            )}

            <PlanHistory key={`history-${user.id}`} token={token} user={user} />
          </Card>

          <Suspense fallback={<Card title="AI usage this month"><Skeleton className="h-12 w-full" /></Card>}>
            <UsageCard key={`usage-${user.id}`} token={token} user={user} writable={writable} />
          </Suspense>

          <Suspense fallback={null}>
            <UserNotesCard key={`notes-${user.id}`} token={token} user={user} writable={writable} isSuper={isSuper} />
          </Suspense>
        </div>

        <div className="flex-[1_1_300px] min-w-0 flex flex-col gap-4">
          {!writable && (
            <Card title="Account">
              <dl className="m-0 flex flex-col">
                {accountRows.map(([label, value]) => (
                  <div key={label} className="flex items-center justify-between gap-3 py-2.5 border-b border-line-soft last:border-b-0 text-sm">
                    <dt className="text-muted">{label}</dt>
                    <dd className="m-0 font-semibold text-ink text-right break-words min-w-0">{value}</dd>
                  </div>
                ))}
              </dl>
            </Card>
          )}

          <Suspense fallback={null}>
            <UserSignInCard token={token} user={user} writable={writable} onRefresh={onRefresh} />
            {canAct && <UserFixCard token={token} user={user} onRefresh={onRefresh} />}
          </Suspense>

          <Card title="Devices" subtitle={`${fmtNum(user.device_count)} signed in`}>
            {devices.length > 0 && (
              <ul className="list-none m-0 p-0 flex flex-col">
                {devices.map((dev, i) => (
                  <li key={i} className="flex items-center gap-3 py-2.5 border-b border-line-soft last:border-b-0 text-[13px]">
                    <Smartphone size={18} aria-hidden="true" className="flex-shrink-0 text-muted" />
                    <span className="flex-1 min-w-0 font-semibold text-ink">Added {fmtDay(dev.created_at)}</span>
                    <span className="text-muted whitespace-nowrap" title="Last seen">{fmtRelativeDay(dev.last_seen_at)}</span>
                  </li>
                ))}
              </ul>
            )}
            {canAct && (
              <div>
                <Button size="sm" icon={LogOut} onClick={actions.doSignOut}>Sign out everywhere</Button>
              </div>
            )}
          </Card>

          {canAct && (
            <Card title="Account details">
              <TextField label="Name" value={profile.name} onChange={(e) => profile.setName(e.target.value)} maxLength={100}
                error={profile.nameInvalid ? 'A name needs at least 2 characters.' : undefined} />
              {isSuper && (
                <div className="flex flex-wrap items-end gap-2 min-w-0">
                  <TextField label="Sign-in email" value={user.email} readOnly className="flex-1 basis-[200px]" />
                  <Button size="sm" icon={Mail} onClick={actions.openEmail} className="mb-1">Correct sign-in email</Button>
                </div>
              )}
              <SelectField label="Default currency" value={profile.currency} onChange={(e) => profile.setCurrency(e.target.value)}
                hint={profile.currencyLoadFailed ? "Couldn't load the currency list. Reload to change it." : undefined}>
                {profile.currencyOptions.map((c) => (
                  <option key={c.code} value={c.code}>{currencyLabel(c)}</option>
                ))}
              </SelectField>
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
                    <span className="font-semibold text-ink text-sm">Delete account</span>
                    <span className="text-xs text-muted">Hidden for 30 days, then removed for good. You can restore it from Recently deleted until then.</span>
                  </div>
                  <Button size="sm" variant="danger" icon={Trash2} onClick={actions.openDelete}>Delete</Button>
                </div>
              )}
            </section>
          )}
        </div>
      </div>

      {actions.modals}

      <Suspense fallback={null}>
        {tagging && <TagPicker token={token} user={user} onClose={() => setTagging(false)} onSaved={onRefresh} />}
        {trialDialog && <TrialDaysDialog token={token} user={user} onClose={() => setTrialDialog(false)} onDone={onRefresh} />}
      </Suspense>
    </div>
  );
};

export default UserDetail;

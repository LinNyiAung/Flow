import { useState, useEffect, useRef } from 'react';
import { ArrowUpCircle, Check, ChevronRight, CheckCircle, ExternalLink, Mail } from 'lucide-react';
import {
  getUpgradeRequests, getUpgradeRequestCounts, getAssignees, assignUpgradeRequest, markUpgradeRequestDone,
  dismissUpgradeRequest, grantUpgradeRequest,
  errorMessage, canWrite, ApiError, parseLocalDate, toLocalDateInput, parseAmount, paymentNote,
} from './api';
import { AmountReceivedField, useConfirm, useNotify } from './ui';
import { PLAN_TONE, planLabel } from './planLabels';
import {
  Badge, Button, Card, EmptyState, ErrorState, PageHeader, ReloadButton, Segmented, Skeleton, TextField, cx,
} from './kit';
import { fmtAgo, fmtDay } from './yangonTime';
import { personInitials } from './people';
import { GRANT_CHIPS, addMonths, fmtInputDay, grantBase, quotedNote } from './upgradeShared';
import { AssigneeChip } from './AssigneeChip';
import { RenewDialog } from './RenewDialog';
import { requestTabs } from './assignShared';
import { hasRenewOffer, quotedLine, renewButtonLabel, fillAmountLabel } from './renewShared';

const PAGE_SIZE = 50;

const STATUS_TONE = { pending: 'gold', done: 'jade', dismissed: 'grey' };

// What to contact the user with: the Viber number they gave, otherwise the email of their account.
const viberLink = (number) => `viber://chat?number=${encodeURIComponent(number)}`;

// The price the user picked in the app; nothing when the plan had no price.
const BILLING_LABELS = { month: 'Monthly', year: 'Yearly' };

const PlanBadge = ({ plan }) => <Badge tone={PLAN_TONE[plan] ?? 'blue'}>{planLabel(plan)}</Badge>;

// The loading look: three cards as grey shapes.
function RequestsSkeleton() {
  return (
    <div aria-busy="true" aria-label="Loading upgrade requests" className="flex flex-col gap-3">
      {[0, 1, 2].map((i) => (
        <div key={i} className="bg-card border border-line rounded-2xl p-5 flex flex-col gap-4">
          <div className="flex items-center gap-3">
            <Skeleton className="w-8 h-8 !rounded-full flex-shrink-0" />
            <div className="flex-1 flex flex-col gap-1.5">
              <Skeleton className="h-3 w-2/5 max-w-[180px]" />
              <Skeleton className="h-3 w-3/5 max-w-[240px]" />
            </div>
            <Skeleton className="h-[22px] w-24" />
          </div>
          <Skeleton className="h-10 w-full" />
          <Skeleton className="h-8 w-2/3" />
        </div>
      ))}
    </div>
  );
}

// One request (UpgradeRequests, PhoneUpgrade): who, from which plan to which, the note, how to reach them, the buttons.
function RequestCard({
  item, status, writable, first, busy, grant, grantBusy, token, adminId, assignees,
  onOpenUser, onGrant, onGrantChange, onGrantCancel, onGrantConfirm, onHandle, onAssign, onRenew,
}) {
  const pendingItem = writable && item.status === 'pending';
  return (
    <article data-request-id={item.id} className={cx(
      'bg-card rounded-2xl shadow-card p-4 md:px-5 md:py-[18px] flex flex-col gap-3.5 min-w-0',
      first && status === 'pending' ? 'border-[1.5px] border-jade' : 'border border-line',
    )}>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-3">
        <div className="flex items-center gap-2.5 flex-1 basis-[240px] min-w-0">
          <span aria-hidden="true" className="flex-shrink-0 w-8 h-8 rounded-full bg-jade-container text-jade inline-flex items-center justify-center text-[11px] font-extrabold">
            {personInitials(item.name, item.email)}
          </span>
          <div className="flex flex-col gap-px min-w-0">
            <span className="font-bold text-ink flex flex-wrap items-center gap-x-1.5 min-w-0">
              <span className="break-words min-w-0">{item.name}</span>
              {item.is_renewal && (
                <span title="The user asks to keep the plan they have: extend its end date on the user's page">
                  <Badge tone="blue">Renewal</Badge>
                </span>
              )}
            </span>
            <span className="text-xs text-muted break-all">{item.email}</span>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <PlanBadge plan={item.current_plan} />
          {item.is_trial && (
            <span className="text-xs text-muted">{item.trial_ends_at ? `On trial until ${fmtDay(item.trial_ends_at)}` : 'On trial'}</span>
          )}
          <ChevronRight size={16} aria-hidden="true" className="flex-shrink-0 text-muted" />
          <PlanBadge plan={item.requested_plan} />
          {BILLING_LABELS[item.billing] && (
            <span className="text-xs font-semibold text-body">{BILLING_LABELS[item.billing]}</span>
          )}
        </div>

        <div className="text-[13px] text-muted md:text-right md:min-w-[110px]">
          {status === 'pending' ? (
            fmtAgo(item.created_at)
          ) : (
            <>
              <Badge tone={STATUS_TONE[item.status] ?? 'gold'} className="capitalize">{item.status}</Badge>
              <div className="mt-1">{fmtAgo(item.handled_at)}</div>
              <div className="text-xs">requested {fmtAgo(item.created_at)}</div>
            </>
          )}
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-x-4 gap-y-2 min-w-0">
        <AssigneeChip item={item} adminId={adminId} assignees={assignees} writable={pendingItem} onAssign={onAssign} />
      </div>

      {quotedNote(item.note) && (
        <div className="text-sm text-body leading-normal px-3.5 py-2.5 rounded-xl bg-page border border-line-soft whitespace-pre-wrap break-words">
          {quotedNote(item.note)}
        </div>
      )}

      {grant && (
        <GrantPanel
          item={item} grant={grant} busy={grantBusy} token={token}
          onChange={onGrantChange} onCancel={onGrantCancel} onConfirm={onGrantConfirm}
        />
      )}

      <div className="flex flex-wrap items-center gap-2 min-w-0">
        <div className="flex-1 basis-[220px] min-w-0 text-[13px]">
          {item.viber_number ? (
            <a href={viberLink(item.viber_number)} className="inline-flex items-center gap-1.5 font-bold break-all">
              <ExternalLink size={14} aria-hidden="true" className="flex-shrink-0" />Viber {item.viber_number}
            </a>
          ) : writable ? (
            <a href={`mailto:${encodeURIComponent(item.email)}`} title={item.email} className="inline-flex items-center gap-1.5 font-bold break-all">
              <Mail size={14} aria-hidden="true" className="flex-shrink-0" />No Viber number: email them
            </a>
          ) : (
            // A moderator only has the masked email, so there is nothing to write to.
            <span className="inline-flex items-center gap-1.5 font-bold text-muted break-all">
              <Mail size={14} aria-hidden="true" className="flex-shrink-0" />No Viber number given
            </span>
          )}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Button variant="ghost" size="sm" onClick={() => onOpenUser && onOpenUser(item.user_id)}>Open user</Button>
          {pendingItem && (
            <>
              <Button size="sm" onClick={() => onHandle(item, 'dismiss')} disabled={busy || !!grant}>Dismiss</Button>
              <Button size="sm" icon={Check} onClick={() => onHandle(item, 'done')} disabled={busy || !!grant}>Mark done</Button>
              {hasRenewOffer(item) && (
                <Button variant="primary" size="sm" data-renew-button onClick={() => onRenew(item)} disabled={busy || !!grant}>
                  {renewButtonLabel(item.renew_as_before)}
                </Button>
              )}
              <Button variant={hasRenewOffer(item) ? 'secondary' : 'primary'} size="sm" data-grant-button onClick={() => onGrant(item)} disabled={busy || !!grant}>
                Grant {planLabel(item.requested_plan)}
              </Button>
            </>
          )}
        </div>
      </div>
    </article>
  );
}

// The inline Grant form inside a card (design: "Grant Pro to Thura"). Typing problems and failed requests show here,
// with what was typed kept.
function GrantPanel({ item, grant, busy, token, onChange, onCancel, onConfirm }) {
  const plan = planLabel(item.requested_plan);
  const who = item.name || item.email;
  const [opened] = useState(() => Date.now());   // when the form opened: a date counts as future against this
  const firstField = useRef(null);
  useEffect(() => { firstField.current?.focus(); }, []);   // the Grant button that opened the form is disabled, so focus moves here
  const base = grantBase(item, new Date(opened));
  const endDate = parseLocalDate(grant.date, true);
  const endIso = endDate && endDate.getTime() > opened ? endDate.toISOString() : null;   // the amount hint asks about this date
  const ends = fmtInputDay(grant.date);
  const asked = quotedLine(item);   // empty unless both prices are known and differ; never recorded by itself (R26)
  return (
    <div className="flex flex-col gap-3.5 p-4 rounded-xl bg-jade-container">
      <div className="text-sm font-bold text-ink">Grant {plan} to {item.name ? item.name.split(' ')[0] : item.email}</div>
      <div className="flex flex-wrap items-start gap-4 min-w-0">
        <div className="w-full sm:w-[200px] min-w-0">
          <TextField
            ref={firstField} id={`grant-until-${item.id}`} label="Plan ends on" type="date" value={grant.date} min={toLocalDateInput(new Date())}
            hint="The end of that day, your time" disabled={busy}
            onChange={(e) => onChange({ ...grant, date: e.target.value })}
          />
        </div>
        <div className="w-full sm:w-[220px] min-w-0">
          <AmountReceivedField
            id={`grant-amount-${item.id}`} token={token} userId={item.user_id} plan={item.requested_plan}
            expiresAt={endIso} value={grant.amount} disabled={busy}
            onChange={(text) => onChange({ ...grant, amount: text })}
          />
        </div>
        <div role="group" aria-label="Quick plan length" className="flex flex-wrap gap-1.5 sm:pt-[22px]">
          {GRANT_CHIPS.map((chip) => (
            <button
              key={chip.months} type="button" disabled={busy}
              onClick={() => onChange({ ...grant, date: toLocalDateInput(addMonths(base, chip.months)) })}
              className={cx(
                'h-8 px-3 rounded-lg text-[13px] font-semibold border border-outline bg-card text-ink cursor-pointer hover:bg-hover',
                'focus-visible:outline focus-visible:outline-2 focus-visible:outline-jade disabled:opacity-60 disabled:cursor-not-allowed',
              )}
            >
              {chip.label}
            </button>
          ))}
        </div>
      </div>
      {asked && (
        <div className="flex flex-wrap items-center gap-2.5">
          <span className="text-[13px] text-body">{asked}</span>
          <Button size="sm" disabled={busy} onClick={() => onChange({ ...grant, amount: String(item.quoted_price_mmk) })}>
            {fillAmountLabel(item.quoted_price_mmk)}
          </Button>
        </div>
      )}
      <p className="m-0 text-[13px] font-medium leading-normal text-body break-words">
        {who}{item.name ? ` (${item.email})` : ''} gets {plan}{item.is_renewal ? ' (renewal)' : ''}{ends ? ` until ${ends}` : ''} and the request is marked done.
      </p>
      {grant.error && <p role="alert" className="m-0 text-sm text-red break-words">{grant.error}</p>}
      <div className="flex flex-wrap items-center justify-end gap-2">
        <Button variant="ghost" size="sm" onClick={onCancel} disabled={busy}>Cancel</Button>
        <Button variant="primary" size="sm" onClick={onConfirm} busy={busy} disabled={busy}>
          {ends ? `Grant ${plan} until ${ends}` : `Grant ${plan}`}
        </Button>
      </div>
    </div>
  );
}

/**
 * Users' requests to be moved to Plus or Pro. Moderators can view and open the user; admins can also mark a request
 * done or dismiss it. Setting the user's plan (user detail) marks the request done by itself.
 *
 * onOpenUser(userId): show that user's page. onOpenUsers(): go to the Users tab. onChanged(): a request was handled
 * (the sidebar count changes). refreshSignal: the dashboard's refresh counter. The list reloads whenever it changes,
 * because a plan change or a user delete from the user's page can answer or remove a request.
 */
const UpgradeRequests = ({ token, adminRole, adminId, onOpenUser, onOpenUsers, onChanged, pendingCount = null, refreshSignal = 0 }) => {
  const [status, setStatus] = useState('pending');
  const [refreshKey, setRefreshKey] = useState(0);
  const [list, setList] = useState({ key: null, items: [], hasMore: false, exhausted: false, error: null });
  const [loadingMore, setLoadingMore] = useState(false);
  const [busyId, setBusyId] = useState(null);
  const [grant, setGrant] = useState(null); // { item, date: 'YYYY-MM-DD', amount: text of the Amount received box, error, busy }
  const [counts, setCounts] = useState(null);   // { pending, mine }
  const [assignees, setAssignees] = useState([]);
  const [renewing, setRenewing] = useState(null);   // the request whose Renew dialog is open

  const notify = useNotify();
  const askConfirm = useConfirm();
  const writable = canWrite(adminRole);
  const statuses = requestTabs(adminRole, {
    pending: Number.isFinite(counts?.pending) ? counts.pending : (Number.isFinite(pendingCount) ? pendingCount : undefined),
    mine: counts?.mine,
  });
  const listStatus = status === 'mine' ? 'pending' : status;   // Mine is the pending requests assigned to me
  const queryKey = `${status}|${refreshKey}|${refreshSignal}`;
  const loading = list.key !== queryKey;

  useEffect(() => {
    let cancelled = false;
    getUpgradeRequests(token, { status: listStatus, mine: status === 'mine' ? true : undefined, skip: 0, limit: PAGE_SIZE })
      .then((data) => {
        if (cancelled) return;
        const items = Array.isArray(data) ? data : [];
        setList({ key: queryKey, items, hasMore: items.length === PAGE_SIZE, exhausted: false, error: null });
      })
      .catch((err) => {
        if (cancelled) return;
        console.error(err);
        setList({ key: queryKey, items: [], hasMore: false, exhausted: false, error: errorMessage(err, 'Failed to load upgrade requests') });
      });
    return () => { cancelled = true; };
  }, [token, status, listStatus, queryKey]);

  // The tab counts (Pending and Mine) are read again whenever the list is.
  useEffect(() => {
    let cancelled = false;
    getUpgradeRequestCounts(token)
      .then((data) => { if (!cancelled) setCounts(data); })
      .catch((err) => { if (!cancelled) console.error(err); });
    return () => { cancelled = true; };
  }, [token, queryKey]);

  // People who can take a request (admins and up only; a moderator has no menu and no call).
  useEffect(() => {
    if (!writable) return undefined;
    let cancelled = false;
    getAssignees(token)
      .then((data) => { if (!cancelled) setAssignees(Array.isArray(data?.items) ? data.items : []); })
      .catch((err) => { if (!cancelled) console.error(err); });
    return () => { cancelled = true; };
  }, [token, writable]);

  const refresh = () => setRefreshKey((k) => k + 1);
  const reloadFromHeader = () => {
    refresh();
    if (onChanged) onChanged();   // the menu's count follows the list
  };

  // Where keyboard focus goes once the Grant form has closed: back to that card's Grant button, or after a grant to the
  // next card's first action (the page title when no card is left). Set by the closing handlers, used after the render.
  const rootRef = useRef(null);
  const focusAfter = useRef(null);   // { grantFor: id } | { nextTo: id }
  useEffect(() => {
    const target = focusAfter.current;
    if (!target || grant || !rootRef.current) return;
    focusAfter.current = null;
    const root = rootRef.current;
    const cards = [...root.querySelectorAll('[data-request-id]')];
    if (target.grantFor !== undefined) {
      const card = cards.find((c) => c.dataset.requestId === String(target.grantFor));
      card?.querySelector('[data-grant-button]')?.focus();
    } else {
      const next = cards.find((c) => c.dataset.requestId === String(target.nextTo));
      const action = next?.querySelector('button:not([disabled]), a[href]');
      (action || root.querySelector('h1'))?.focus();
    }
  });

  const loadMore = async () => {
    const keyAtStart = queryKey;
    setLoadingMore(true);
    try {
      const data = await getUpgradeRequests(token, { status: listStatus, mine: status === 'mine' ? true : undefined, skip: list.items.length, limit: PAGE_SIZE });
      const items = Array.isArray(data) ? data : [];
      setList((prev) => {
        if (prev.key !== keyAtStart) return prev; // filter or refresh changed meanwhile: drop the stale page
        const seen = new Set(prev.items.map((r) => r.id));
        return {
          ...prev,
          items: [...prev.items, ...items.filter((r) => !seen.has(r.id))],
          hasMore: items.length === PAGE_SIZE,
          exhausted: items.length === 0,
        };
      });
    } catch (err) {
      notify('error', errorMessage(err, 'Failed to load more upgrade requests'));
    } finally {
      setLoadingMore(false);
    }
  };

  // A handled request leaves the Pending list; in the other lists it is updated in place from the response.
  const applyHandled = (id, response) => {
    setGrant((g) => (g && g.item.id === id ? null : g));
    setList((prev) => {
      if (listStatus === 'pending' || !response || typeof response !== 'object') {
        return { ...prev, items: prev.items.filter((r) => r.id !== id) };
      }
      const patch = {};
      if (response.status) patch.status = response.status;
      if (response.handled_at) patch.handled_at = response.handled_at;
      return { ...prev, items: prev.items.map((r) => (r.id === id ? { ...r, ...patch } : r)) };
    });
  };

  const handle = async (item, action) => {
    const who = item.name || item.email;
    const perform = async () => {
      setBusyId(item.id);
      try {
        const response = await (action === 'done' ? markUpgradeRequestDone : dismissUpgradeRequest)(token, item.id);
        applyHandled(item.id, response);
        notify('success', action === 'done' ? `Marked ${who}'s request as done.` : `Dismissed ${who}'s request.`);
      } catch (err) {
        // 409: someone else (or a plan change) already handled it. 404: the request or its user is gone.
        // Either way the list is reloaded from page one and shows what is true now.
        if (err instanceof ApiError && err.status === 409) {
          refresh();
          notify('error', 'That request was already handled, so the list has been refreshed.');
        } else if (err instanceof ApiError && err.status === 404) {
          refresh();
          notify('error', 'That request no longer exists, so the list has been refreshed.');
        } else {
          throw err;
        }
      } finally {
        setBusyId(null);
        if (onChanged) onChanged();
      }
    };
    if (action === 'dismiss') {
      await askConfirm({
        title: 'Dismiss this request?',
        message: `Dismiss ${who}'s request for ${planLabel(item.requested_plan)}? They are told it was declined.`,
        confirmLabel: 'Dismiss',
        tone: 'warning',
        errorText: 'Failed to update the request',
        run: perform,
      });
      return;
    }
    try {
      await perform();
    } catch (err) {
      notify('error', errorMessage(err, 'Failed to update the request'));
    }
  };

  // Assigning is a label, not a lock. In Mine a request that is no longer mine leaves the list; elsewhere it is updated in place.
  const assign = async (item, adminToAssign) => {
    try {
      const row = await assignUpgradeRequest(token, item.id, adminToAssign);
      const assignedTo = row?.assigned_to ?? null;
      setList((prev) => ({
        ...prev,
        items: status === 'mine' && assignedTo?.id !== adminId
          ? prev.items.filter((r) => r.id !== item.id)
          : prev.items.map((r) => (r.id === item.id ? { ...r, assigned_to: assignedTo } : r)),
      }));
      getUpgradeRequestCounts(token).then(setCounts).catch((err) => console.error(err));
      notify('success', assignedTo ? `Assigned ${item.name || item.email}'s request to ${assignedTo.name}.` : `Unassigned ${item.name || item.email}'s request.`);
    } catch (err) {
      if (err instanceof ApiError && (err.status === 409 || err.status === 404)) refresh();   // handled or gone: show what is true now
      throw err;
    }
  };

  const closeRenew = (arg) => {
    setRenewing(null);
    if (arg && arg.reload) { refresh(); if (onChanged) onChanged(); }
  };

  const openGrant = (item) => {
    const until = item.grant_until ? new Date(item.grant_until) : null;
    setGrant({ item, date: until ? toLocalDateInput(until) : '', amount: '', error: null, busy: false });
  };

  // Runs from the inline Grant form: a problem with what was typed, or a failed request, shows in the form with the
  // typed text kept. A request that was handled or removed meanwhile refreshes the list and closes the form.
  const confirmGrant = async () => {
    const { item, date, amount } = grant;
    const fail = (text) => setGrant((g) => (g && g.item.id === item.id ? { ...g, error: text, busy: false } : g));
    const received = parseAmount(amount);
    if (received.problem) { fail(received.problem); return; }
    const end = parseLocalDate(date, true); // end of that local day
    if (!end) { fail('Pick an end date.'); return; }
    if (end.getTime() <= Date.now()) { fail('The end date must be in the future.'); return; }
    setGrant((g) => (g ? { ...g, error: null, busy: true } : g));
    try {
      const response = await grantUpgradeRequest(token, item.id, end.toISOString(), received.value);
      const at = list.items.findIndex((r) => r.id === item.id);
      focusAfter.current = { nextTo: at >= 0 ? list.items[at + 1]?.id : undefined };
      applyHandled(item.id, response);
      notify('success', `Granted ${planLabel(item.requested_plan)} to ${item.name || item.email} until ${fmtInputDay(date)}${paymentNote(response?.payment, received.value !== null)}.`);
      setGrant(null);
    } catch (err) {
      // 409 (already handled, would downgrade, no end date): the message says what to do. 404: gone.
      if (err instanceof ApiError && (err.status === 409 || err.status === 404)) {
        refresh();
        notify('error', errorMessage(err, 'Failed to grant the plan'));
        setGrant(null);
      } else {
        fail(errorMessage(err, 'Failed to grant the plan'));
      }
    } finally {
      if (onChanged) onChanged();
    }
  };

  const items = list.items;
  // A form only shows for a request still in the list: after a reload without it, no button stays disabled.
  const openGrantState = grant && items.some((r) => r.id === grant.item.id) ? grant : null;
  const changeStatus = (next) => { setGrant(null); setStatus(next); };

  return (
    <div ref={rootRef} className="flex flex-col gap-6">
      <PageHeader
        group="People"
        title="Upgrade requests"
        description={writable
          ? 'People asking for Plus or Pro from the app. Grant the plan in one step, or change it on their page and the request closes by itself.'
          : 'People asking for Plus or Pro from the app.'}
        actions={<ReloadButton onClick={reloadFromHeader} loading={loading} />}
      />

      <div className="flex flex-wrap items-center gap-x-3 gap-y-2 min-w-0">
        <Segmented label="Status" options={statuses} value={status} onChange={changeStatus} />
        {listStatus === 'pending' && (
          <p className="m-0 ml-auto text-[13px] font-medium leading-normal text-muted">Oldest first, so nobody waits too long.</p>
        )}
      </div>

      {loading ? (
        <RequestsSkeleton />
      ) : list.error ? (
        <ErrorState title={list.error} onRetry={refresh} />
      ) : items.length === 0 && !list.hasMore ? (
        status === 'pending' ? (
          <Card>
            <div className="flex flex-col items-center gap-3.5 px-4 py-10 text-center">
              <span className="w-16 h-16 rounded-full bg-jade-container text-jade inline-flex items-center justify-center">
                <CheckCircle size={30} aria-hidden="true" />
              </span>
              <h2 className="m-0 text-xl font-extrabold text-ink">You’re all caught up</h2>
              <p className="m-0 max-w-[420px] text-sm leading-relaxed text-muted">
                No one is waiting for a plan. New requests show here, and the number next to Upgrade requests in the menu tells you when one comes in.
              </p>
              <div className="flex flex-wrap items-center justify-center gap-2">
                <Button onClick={() => changeStatus('done')}>See done requests</Button>
                {onOpenUsers && <Button variant="ghost" onClick={onOpenUsers}>Open users</Button>}
              </div>
            </div>
          </Card>
        ) : (
          <Card><EmptyState icon={ArrowUpCircle} title={status === 'mine' ? 'Nothing is assigned to you' : `No ${status} requests`} /></Card>
        )
      ) : (
        <>
          <div className="flex flex-col gap-3 min-w-0">
            {items.map((item, index) => (
              <RequestCard
                key={item.id}
                item={item}
                status={listStatus}
                writable={writable}
                first={index === 0}
                busy={busyId === item.id}
                token={token}
                adminId={adminId}
                assignees={assignees}
                grant={openGrantState && openGrantState.item.id === item.id ? openGrantState : null}
                grantBusy={!!openGrantState?.busy}
                onOpenUser={onOpenUser}
                onGrant={openGrant}
                onGrantChange={setGrant}
                onGrantCancel={() => { focusAfter.current = { grantFor: item.id }; setGrant(null); }}
                onGrantConfirm={confirmGrant}
                onHandle={handle}
                onAssign={assign}
                onRenew={setRenewing}
              />
            ))}
          </div>
          {list.hasMore && (
            <div className="flex justify-center">
              <Button size="sm" busy={loadingMore} onClick={loadMore}>Load more</Button>
            </div>
          )}
          {list.exhausted && !list.hasMore && (
            <div className="text-center text-sm text-muted">No more.</div>
          )}
        </>
      )}
      {renewing && hasRenewOffer(renewing) && (
        <RenewDialog
          token={token} person={{ user_id: renewing.user_id, name: renewing.name }} offer={renewing.renew_as_before}
          requestId={renewing.id} quoted={renewing}
          onClose={closeRenew}
          onDone={() => { applyHandled(renewing.id, null); if (onChanged) onChanged(); }}
        />
      )}
    </div>
  );
};

export default UpgradeRequests;

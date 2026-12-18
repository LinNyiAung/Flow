import { useState, useEffect } from 'react';
import { ArrowUpCircle, Check, ChevronRight, CheckCircle, ExternalLink, Mail, RefreshCw } from 'lucide-react';
import {
  getUpgradeRequests, markUpgradeRequestDone, dismissUpgradeRequest, grantUpgradeRequest,
  errorMessage, canWrite, ApiError, parseLocalDate, toLocalDateInput, parseAmount, paymentNote,
} from './api';
import { AmountReceivedField, useConfirm, useNotify } from './ui';
import { PLAN_TONE, planLabel } from './planLabels';
import ActionModal from './ActionModal';
import {
  Badge, Button, Card, EmptyState, ErrorState, IconButton, PageHeader, Segmented, Skeleton, TextField,
} from './kit';

const PAGE_SIZE = 50;

const STATUSES = [
  { value: 'pending', label: 'Pending' },
  { value: 'done', label: 'Done' },
  { value: 'dismissed', label: 'Dismissed' },
];

const STATUS_TONE = { pending: 'gold', done: 'jade', dismissed: 'grey' };

// What to contact the user with: the Viber number they gave, otherwise the email of their account.
const viberLink = (number) => `viber://chat?number=${encodeURIComponent(number)}`;

// The price the user picked in the app; nothing when the plan had no price.
const BILLING_LABELS = { month: 'Monthly', year: 'Yearly' };

const fmtDate = (iso) => (iso ? new Date(iso).toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' }) : '');

const initials = (name) => {
  const parts = String(name || '').trim().split(/\s+/).filter(Boolean);
  if (parts.length === 0) return '?';
  return (parts.length === 1 ? parts[0].slice(0, 2) : parts[0][0] + parts[1][0]).toUpperCase();
};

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
function RequestCard({ item, status, writable, busy, grantBusy, onOpenUser, onGrant, onHandle }) {
  const pendingItem = writable && item.status === 'pending';
  return (
    <article className="bg-card border border-line rounded-2xl shadow-[0_1px_2px_rgba(16,24,21,0.05)] p-4 md:px-5 md:py-[18px] flex flex-col gap-3.5 min-w-0">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-3">
        <div className="flex items-center gap-2.5 flex-1 basis-[240px] min-w-0">
          <span aria-hidden="true" className="flex-shrink-0 w-8 h-8 rounded-full bg-jade-container text-jade inline-flex items-center justify-center text-[11px] font-extrabold">
            {initials(item.name || item.email)}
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
            <span className="text-xs text-muted">{item.trial_ends_at ? `On trial until ${fmtDate(item.trial_ends_at)}` : 'On trial'}</span>
          )}
          <ChevronRight size={16} aria-hidden="true" className="flex-shrink-0 text-muted" />
          <PlanBadge plan={item.requested_plan} />
          {BILLING_LABELS[item.billing] && (
            <span className="text-xs font-semibold text-body">{BILLING_LABELS[item.billing]}</span>
          )}
        </div>

        <div className="text-[13px] text-muted md:text-right md:min-w-[110px]">
          {status === 'pending' ? (
            fmtDate(item.created_at)
          ) : (
            <>
              <Badge tone={STATUS_TONE[item.status] ?? 'gold'} className="capitalize">{item.status}</Badge>
              <div className="mt-1">{fmtDate(item.handled_at)}</div>
              <div className="text-xs">requested {fmtDate(item.created_at)}</div>
            </>
          )}
        </div>
      </div>

      <div className="text-sm text-body leading-normal px-3.5 py-2.5 rounded-xl bg-page border border-line-soft whitespace-pre-wrap break-words">
        {item.note || <span className="text-muted">No note</span>}
      </div>

      <div className="flex flex-wrap items-center gap-2 min-w-0">
        <div className="flex-1 basis-[220px] min-w-0 text-[13px]">
          {item.viber_number ? (
            <>
              <div className="text-xs text-muted mb-0.5">Contact on Viber</div>
              <a href={viberLink(item.viber_number)} className="inline-flex items-center gap-1.5 font-bold break-all">
                <ExternalLink size={14} aria-hidden="true" className="flex-shrink-0" />{item.viber_number}
              </a>
            </>
          ) : (
            <>
              <div className="text-xs text-muted mb-0.5">No Viber number: email them</div>
              <a href={`mailto:${encodeURIComponent(item.email)}`} className="inline-flex items-center gap-1.5 font-bold break-all">
                <Mail size={14} aria-hidden="true" className="flex-shrink-0" />{item.email}
              </a>
            </>
          )}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Button variant="ghost" size="sm" onClick={() => onOpenUser && onOpenUser(item.user_id)}>Open user</Button>
          {pendingItem && (
            <>
              <Button size="sm" onClick={() => onHandle(item, 'dismiss')} disabled={busy}>Dismiss</Button>
              <Button size="sm" icon={Check} onClick={() => onHandle(item, 'done')} disabled={busy}>Mark done</Button>
              <Button variant="primary" size="sm" onClick={() => onGrant(item)} disabled={busy || grantBusy}>
                Grant {planLabel(item.requested_plan)} for 1 {item.billing === 'year' ? 'year' : 'month'}
              </Button>
            </>
          )}
        </div>
      </div>
    </article>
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
const UpgradeRequests = ({ token, adminRole, onOpenUser, onOpenUsers, onChanged, refreshSignal = 0 }) => {
  const [status, setStatus] = useState('pending');
  const [refreshKey, setRefreshKey] = useState(0);
  const [list, setList] = useState({ key: null, items: [], hasMore: false, exhausted: false, error: null });
  const [loadingMore, setLoadingMore] = useState(false);
  const [busyId, setBusyId] = useState(null);
  const [grant, setGrant] = useState(null); // { item, date: 'YYYY-MM-DD', amount: text of the Amount received box }

  const notify = useNotify();
  const askConfirm = useConfirm();
  const writable = canWrite(adminRole);
  const queryKey = `${status}|${refreshKey}|${refreshSignal}`;
  const loading = list.key !== queryKey;

  useEffect(() => {
    let cancelled = false;
    getUpgradeRequests(token, { status, skip: 0, limit: PAGE_SIZE })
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
  }, [token, status, queryKey]);

  const refresh = () => setRefreshKey((k) => k + 1);

  const loadMore = async () => {
    const keyAtStart = queryKey;
    setLoadingMore(true);
    try {
      const data = await getUpgradeRequests(token, { status, skip: list.items.length, limit: PAGE_SIZE });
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
    setList((prev) => {
      if (status === 'pending' || !response || typeof response !== 'object') {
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

  const openGrant = (item) => {
    const until = item.grant_until ? new Date(item.grant_until) : null;
    setGrant({ item, date: until ? toLocalDateInput(until) : '', amount: '' });
  };

  // Runs inside the Grant pop-up: a problem with what was typed, or a failed request, throws and shows in the pop-up
  // with the typed text kept. A request that was handled or removed meanwhile refreshes the list and closes it.
  const confirmGrant = async () => {
    const { item, date, amount } = grant;
    const received = parseAmount(amount);
    if (received.problem) throw new Error(received.problem);
    const end = parseLocalDate(date, true); // end of that local day
    if (!end) throw new Error('Pick an end date.');
    if (end.getTime() <= Date.now()) throw new Error('The end date must be in the future.');
    try {
      const response = await grantUpgradeRequest(token, item.id, end.toISOString(), received.value);
      applyHandled(item.id, response);
      notify('success', `Granted ${planLabel(item.requested_plan)} to ${item.name || item.email} until ${fmtDate(end.toISOString())}${paymentNote(response?.payment, received.value !== null)}.`);
      setGrant(null);
    } catch (err) {
      // 409 (already handled, would downgrade, no end date): the message says what to do. 404: gone.
      if (err instanceof ApiError && (err.status === 409 || err.status === 404)) {
        refresh();
        notify('error', errorMessage(err, 'Failed to grant the plan'));
        setGrant(null);
      } else {
        throw err;
      }
    } finally {
      if (onChanged) onChanged();
    }
  };

  const items = list.items;
  // The end date the grant will use is the one in the pop-up (it is always sent), so the amount hint asks about it.
  const grantEndDate = grant ? parseLocalDate(grant.date, true) : null;
  const grantEnd = grantEndDate && grantEndDate.getTime() > Date.now() ? grantEndDate.toISOString() : null;

  return (
    <div className="flex flex-col gap-6">
      <div className="hidden md:block">
        <PageHeader
          group="People"
          title="Upgrade requests"
          description={`Users asking for Plus or Pro. Grant the requested plan in one click, or set their plan from the user panel and the request is marked done by itself${writable ? '' : ' (read-only)'}.`}
        />
      </div>

      <div className="flex flex-wrap items-center gap-3 min-w-0">
        <Segmented label="Status" options={STATUSES} value={status} onChange={setStatus} />
        <IconButton label="Reload" icon={RefreshCw} onClick={refresh} className={loading ? '[&>svg]:animate-spin' : ''} />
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
                <Button onClick={() => setStatus('done')}>See done requests</Button>
                {onOpenUsers && <Button variant="ghost" onClick={onOpenUsers}>Open users</Button>}
              </div>
            </div>
          </Card>
        ) : (
          <Card><EmptyState icon={ArrowUpCircle} title={`No ${status} requests`} /></Card>
        )
      ) : (
        <>
          <div className="flex flex-col gap-3 min-w-0">
            {items.map((item) => (
              <RequestCard
                key={item.id}
                item={item}
                status={status}
                writable={writable}
                busy={busyId === item.id}
                grantBusy={!!grant}
                onOpenUser={onOpenUser}
                onGrant={openGrant}
                onHandle={handle}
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

      {grant && (
        <ActionModal
          title={`Grant ${planLabel(grant.item.requested_plan)}?`}
          confirmLabel="Grant"
          errorText="Failed to grant the plan"
          onConfirm={confirmGrant}
          onClose={() => setGrant(null)}
        >
          <p className="m-0 break-words">
            {grant.item.name || 'This person'} ({grant.item.email}) gets {planLabel(grant.item.requested_plan)}
            {grant.item.is_renewal ? ' (renewal)' : ''} and the request is marked done.
          </p>
          <TextField
            id="grant-until" label="Plan ends at the end of" type="date" value={grant.date} min={toLocalDateInput(new Date())}
            onChange={(e) => setGrant({ ...grant, date: e.target.value })}
          />
          <AmountReceivedField
            id="grant-amount" token={token} userId={grant.item.user_id} plan={grant.item.requested_plan}
            expiresAt={grantEnd} value={grant.amount}
            onChange={(text) => setGrant({ ...grant, amount: text })}
          />
        </ActionModal>
      )}
    </div>
  );
};

export default UpgradeRequests;

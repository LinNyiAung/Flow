import { useState, useEffect } from 'react';
import { AlertCircle, ArrowUpCircle, Crown, Check, X, Eye, RefreshCw } from 'lucide-react';
import {
  getUpgradeRequests, markUpgradeRequestDone, dismissUpgradeRequest, grantUpgradeRequest,
  errorMessage, canWrite, ApiError, parseLocalDate, toLocalDateInput, parseAmount, paymentNote,
} from './api';
import { AmountReceivedField, ConfirmDialog, useConfirm, useNotify } from './ui';
import { PLAN_BADGE, planLabel } from './planLabels';

const PAGE_SIZE = 50;

const STATUSES = [
  { value: 'pending', label: 'Pending' },
  { value: 'done', label: 'Done' },
  { value: 'dismissed', label: 'Dismissed' },
];

const STATUS_PILL = {
  pending: 'bg-amber-500/10 text-amber-400 border-amber-500/20',
  done: 'bg-emerald-500/10 text-emerald-400 border-emerald-500/20',
  dismissed: 'bg-slate-500/10 text-slate-400 border-slate-500/20',
};

// What to contact the user with: the Viber number they gave, otherwise the email of their account.
const viberLink = (number) => `viber://chat?number=${encodeURIComponent(number)}`;

// The price the user picked in the app; nothing when the plan had no price.
const BILLING_LABELS = { month: 'Monthly', year: 'Yearly' };

const fmtDate = (iso) => (iso ? new Date(iso).toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' }) : '');

const PlanBadge = ({ plan }) => (
  <span className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg text-xs font-semibold border ${PLAN_BADGE[plan] ?? PLAN_BADGE.free}`}>
    {plan !== 'free' && <Crown size={12} />}
    {planLabel(plan)}
  </span>
);

/**
 * Users' requests to be moved to Plus or Pro. Moderators can view and open the user; admins can also mark a request
 * done or dismiss it. Setting the user's plan (user detail) marks the request done by itself.
 *
 * onOpenUser(userId): show that user's detail panel. onChanged(): a request was handled (the sidebar count changes).
 * refreshSignal: the dashboard's refresh counter. The list reloads whenever it changes, because a plan change or a
 * user delete from the user panel can answer or remove a request.
 */
const UpgradeRequests = ({ token, adminRole, onOpenUser, onChanged, refreshSignal = 0 }) => {
  const [status, setStatus] = useState('pending');
  const [refreshKey, setRefreshKey] = useState(0);
  const [list, setList] = useState({ key: null, items: [], hasMore: false, exhausted: false, error: null });
  const [loadingMore, setLoadingMore] = useState(false);
  const [busyId, setBusyId] = useState(null);
  const [grant, setGrant] = useState(null); // { item, date: 'YYYY-MM-DD', amount: text of the Amount received box, error }
  const [grantBusy, setGrantBusy] = useState(false);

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
    setGrant({ item, date: until ? toLocalDateInput(until) : '', amount: '', error: null });
  };

  const confirmGrant = async () => {
    const { item, date, amount } = grant;
    const received = parseAmount(amount);
    if (received.problem) { setGrant({ ...grant, error: received.problem }); return; }
    const end = parseLocalDate(date, true); // end of that local day
    if (!end) { setGrant({ ...grant, error: 'Pick an end date.' }); return; }
    if (end.getTime() <= Date.now()) { setGrant({ ...grant, error: 'The end date must be in the future.' }); return; }
    setGrantBusy(true);
    try {
      const response = await grantUpgradeRequest(token, item.id, end.toISOString(), received.value);
      applyHandled(item.id, response);
      notify('success', `Granted ${planLabel(item.requested_plan)} to ${item.name || item.email} until ${fmtDate(end.toISOString())}${paymentNote(response?.payment, received.value !== null)}.`);
      setGrant(null);
    } catch (err) {
      // 409 (already handled, would downgrade, no end date): the message says what to do. 404: gone.
      if (err instanceof ApiError && (err.status === 409 || err.status === 404)) refresh();
      notify('error', errorMessage(err, 'Failed to grant the plan'));
      setGrant(null);
    } finally {
      setGrantBusy(false);
      if (onChanged) onChanged();
    }
  };

  const items = list.items;
  // The end date the grant will use is the one in the dialog (it is always sent), so the amount hint asks about it.
  const grantEndDate = grant ? parseLocalDate(grant.date, true) : null;
  const grantEnd = grantEndDate && grantEndDate.getTime() > Date.now() ? grantEndDate.toISOString() : null;

  return (
    <div className="animate-slideIn">
      <div className="mb-6 md:mb-8 mt-2 md:mt-0">
        <h1 className="text-3xl md:text-4xl font-bold mb-2 bg-gradient-to-br from-slate-100 to-slate-400 bg-clip-text text-transparent">Upgrade Requests</h1>
        <p className="text-slate-400 font-medium text-sm md:text-base">
          Users asking for Plus or Pro. Grant the requested plan in one click, or set their plan from the user panel and the request is marked done by itself{writable ? '' : ' (read-only)'}.
        </p>
      </div>

      <div className="bg-gradient-to-br from-slate-800/60 to-slate-700/30 p-4 md:p-6 rounded-2xl border border-white/5 mb-6 flex gap-4">
        <select value={status} onChange={(e) => setStatus(e.target.value)} aria-label="Status"
          className="flex-1 md:flex-none px-4 py-3.5 bg-slate-900/50 border border-slate-600/20 rounded-xl text-slate-100 text-[15px] outline-none cursor-pointer focus:border-blue-500/50">
          {STATUSES.map((s) => <option key={s.value} value={s.value}>{s.label}</option>)}
        </select>
        <button onClick={refresh} title="Reload"
          className="px-4 py-3.5 bg-slate-500/20 border border-slate-400/20 rounded-xl text-slate-400 text-[15px] font-semibold flex items-center gap-2 hover:bg-slate-500/30 transition-colors">
          <RefreshCw size={18} className={loading ? 'animate-spin' : ''} />
        </button>
      </div>

      <div className="bg-gradient-to-br from-slate-800/60 to-slate-700/30 rounded-2xl border border-white/5 overflow-hidden">
        {loading ? (
          <div className="p-16 flex items-center justify-center"><RefreshCw size={28} className="animate-spin text-blue-500" /></div>
        ) : list.error ? (
          <div role="alert" className="m-4 p-4 bg-red-500/5 border border-red-500/20 rounded-2xl flex flex-col md:flex-row md:items-center gap-3">
            <AlertCircle size={20} className="text-red-400 flex-shrink-0" />
            <div className="flex-1 text-sm text-red-300">{list.error}</div>
            <button onClick={refresh} className="px-4 py-2 bg-red-500/15 border border-red-500/30 rounded-lg text-red-300 text-sm font-semibold hover:bg-red-500/25 transition-colors flex items-center gap-2 self-start md:self-auto">
              <RefreshCw size={14} /> Retry
            </button>
          </div>
        ) : items.length === 0 && !list.hasMore ? (
          <div className="p-16 text-center text-slate-400 flex flex-col items-center gap-3">
            <ArrowUpCircle size={28} className="text-slate-500" />
            {status === 'pending' ? 'No pending upgrade requests' : `No ${status} requests`}
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full border-collapse min-w-[1000px]">
              <thead>
                <tr className="bg-slate-900/50 border-b border-white/5">
                  {['User', 'Plan', 'Contact', 'Note', status === 'pending' ? 'Requested' : 'Handled', 'Actions'].map((header, i) => (
                    <th key={header} className={`px-6 py-4 text-left text-slate-400 text-xs font-semibold tracking-wider uppercase ${i === 5 ? 'text-center' : ''}`}>{header}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {items.map((item) => (
                  <tr key={item.id} className="border-b border-white/5 hover:bg-slate-800/50 transition-colors align-top">
                    <td className="px-6 py-5">
                      <div className="text-[15px] font-semibold text-slate-100 mb-1">{item.name}</div>
                      <div className="text-xs text-slate-400 break-all">{item.email}</div>
                    </td>
                    <td className="px-6 py-5">
                      <div className="flex items-center gap-2 flex-wrap">
                        <PlanBadge plan={item.current_plan} />
                        {item.is_trial && (
                          <span className="text-xs text-slate-400">{item.trial_ends_at ? `On trial until ${fmtDate(item.trial_ends_at)}` : 'On trial'}</span>
                        )}
                        <span className="text-slate-500">→</span>
                        <PlanBadge plan={item.requested_plan} />
                        {item.is_renewal && (
                          <span
                            className="inline-flex items-center px-2 py-0.5 rounded-md text-xs font-semibold border bg-sky-500/10 text-sky-300 border-sky-500/20"
                            title="The user asks to keep the plan they have: extend its end date on the user's detail panel"
                          >
                            Renewal
                          </span>
                        )}
                        {BILLING_LABELS[item.billing] && (
                          <span className="text-xs font-semibold text-slate-300">{BILLING_LABELS[item.billing]}</span>
                        )}
                      </div>
                    </td>
                    <td className="px-6 py-5 text-sm">
                      {item.viber_number ? (
                        <>
                          <div className="text-xs text-slate-500 mb-0.5">Contact on Viber</div>
                          <a href={viberLink(item.viber_number)} className="text-blue-400 hover:text-blue-300 break-all">{item.viber_number}</a>
                        </>
                      ) : (
                        <>
                          <div className="text-xs text-slate-500 mb-0.5">No Viber number: email them</div>
                          <a href={`mailto:${encodeURIComponent(item.email)}`} className="text-blue-400 hover:text-blue-300 break-all">{item.email}</a>
                        </>
                      )}
                    </td>
                    <td className="px-6 py-5 text-sm text-slate-300 max-w-xs whitespace-pre-wrap break-words">
                      {item.note || <span className="text-slate-500">No note</span>}
                    </td>
                    <td className="px-6 py-5 text-sm text-slate-400">
                      {status === 'pending' ? (
                        fmtDate(item.created_at)
                      ) : (
                        <>
                          <span className={`inline-block text-xs font-medium px-2.5 py-1 rounded-full border capitalize mb-1 ${STATUS_PILL[item.status] ?? STATUS_PILL.pending}`}>{item.status}</span>
                          <div>{fmtDate(item.handled_at)}</div>
                          <div className="text-xs text-slate-500">requested {fmtDate(item.created_at)}</div>
                        </>
                      )}
                    </td>
                    <td className="px-6 py-5">
                      <div className="flex flex-wrap items-center justify-center gap-2">
                        <button onClick={() => onOpenUser && onOpenUser(item.user_id)}
                          className="inline-flex items-center gap-1.5 px-3 py-2 bg-blue-500/15 border border-blue-500/30 rounded-lg text-blue-400 text-[13px] font-semibold hover:bg-blue-500/25 transition-colors">
                          <Eye size={14} /> Open user
                        </button>
                        {writable && item.status === 'pending' && (
                          <>
                            <button onClick={() => openGrant(item)} disabled={busyId === item.id || grantBusy}
                              className="inline-flex items-center gap-1.5 px-3 py-2 bg-violet-500/15 border border-violet-500/30 rounded-lg text-violet-300 text-[13px] font-semibold hover:bg-violet-500/25 transition-colors disabled:opacity-50">
                              <Crown size={14} /> Grant {planLabel(item.requested_plan)} for 1 {item.billing === 'year' ? 'year' : 'month'}
                            </button>
                            <button onClick={() => handle(item, 'done')} disabled={busyId === item.id}
                              className="inline-flex items-center gap-1.5 px-3 py-2 bg-emerald-500/15 border border-emerald-500/30 rounded-lg text-emerald-400 text-[13px] font-semibold hover:bg-emerald-500/25 transition-colors disabled:opacity-50">
                              <Check size={14} /> Mark done
                            </button>
                            <button onClick={() => handle(item, 'dismiss')} disabled={busyId === item.id}
                              className="inline-flex items-center gap-1.5 px-3 py-2 bg-slate-500/15 border border-slate-500/30 rounded-lg text-slate-300 text-[13px] font-semibold hover:bg-slate-500/25 transition-colors disabled:opacity-50">
                              <X size={14} /> Dismiss
                            </button>
                          </>
                        )}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            {list.hasMore && (
              <div className="p-4 border-t border-slate-700 flex justify-center">
                <button
                  onClick={loadMore}
                  disabled={loadingMore}
                  className="px-5 py-2.5 bg-slate-700/60 border border-slate-600 rounded-lg text-slate-300 text-sm font-semibold hover:bg-slate-700 transition-colors flex items-center gap-2 disabled:opacity-50"
                >
                  {loadingMore && <RefreshCw size={14} className="animate-spin" />}
                  Load more
                </button>
              </div>
            )}
            {list.exhausted && !list.hasMore && (
              <div className="p-4 border-t border-slate-700 text-center text-sm text-slate-400">No more.</div>
            )}
          </div>
        )}
      </div>

      {grant && (
        <ConfirmDialog
          title={`Grant ${planLabel(grant.item.requested_plan)}?`}
          message={(
            <div className="space-y-3">
              <div>{grant.item.name || 'This person'} ({grant.item.email}) gets {planLabel(grant.item.requested_plan)}
                {grant.item.is_renewal ? ' (renewal)' : ''} and the request is marked done.</div>
              <label className="block text-xs text-slate-400" htmlFor="grant-until">Plan ends at the end of</label>
              <input id="grant-until" type="date" value={grant.date} min={toLocalDateInput(new Date())}
                onChange={(e) => setGrant({ ...grant, date: e.target.value, error: null })}
                className="w-full px-4 py-3 bg-slate-800/50 border border-slate-600/30 rounded-xl text-slate-100 text-sm outline-none focus:border-blue-500" />
              <AmountReceivedField id="grant-amount" token={token} userId={grant.item.user_id} plan={grant.item.requested_plan}
                expiresAt={grantEnd} value={grant.amount} disabled={grantBusy}
                onChange={(text) => setGrant({ ...grant, amount: text, error: null })} />
              {grant.error && <div role="alert" className="text-xs text-red-400">{grant.error}</div>}
            </div>
          )}
          confirmLabel="Grant"
          tone="warning"
          busy={grantBusy}
          onConfirm={confirmGrant}
          onCancel={() => setGrant(null)}
        />
      )}
    </div>
  );
};

export default UpgradeRequests;

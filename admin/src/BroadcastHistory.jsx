import { useState, useEffect, useRef } from 'react';
import { RefreshCw } from 'lucide-react';
import { getBroadcasts, cancelBroadcast, ApiError, errorMessage } from './api';
import { useConfirm, useNotify } from './ui';
import { fmtYangonDateTime } from './yangonTime';
import { targetLabel, typeLabel } from './broadcastShared';
import { cardCls, btnPlain, btnDanger, LoadError, Spinner } from './MoneyParts';

const PAGE = 50;
const fmtNum = (v) => (Number(v) || 0).toLocaleString();

const STATUS_BADGES = {
  sent: { text: 'Sent', cls: 'bg-emerald-500/15 text-emerald-300' },
  cancelled: { text: 'Cancelled', cls: 'bg-slate-500/15 text-slate-300' },
  missed: { text: 'Missed', cls: 'bg-amber-500/15 text-amber-300' },
  failed: { text: 'Failed', cls: 'bg-red-500/15 text-red-300' },
  sending: { text: 'Sending', cls: 'bg-blue-500/15 text-blue-300' },
};

function ScheduledRow({ row, writable, onCancel }) {
  return (
    <li className="py-3 border-t border-white/5 first:border-t-0">
      <div className="flex flex-wrap items-start justify-between gap-x-3 gap-y-2">
        <div className="min-w-0 flex-1">
          <div className="text-sm font-semibold text-slate-100 break-words min-w-0">{row.title}</div>
          <div className="text-xs text-slate-400 mt-1 break-words">
            {targetLabel(row.target)} · {typeLabel(row.notification_type)}
          </div>
          <div className="text-xs text-slate-300 mt-1">Sends {fmtYangonDateTime(row.send_at)}</div>
          <div className="text-xs text-slate-500 mt-1 break-all">by {row.created_by_email}</div>
        </div>
        {writable && (
          <button type="button" onClick={() => onCancel(row)} className={btnDanger}>Cancel</button>
        )}
      </div>
    </li>
  );
}

function HistoryRow({ row }) {
  const [open, setOpen] = useState(false);
  const badge = STATUS_BADGES[row.status] ?? { text: row.status, cls: 'bg-slate-500/15 text-slate-300' };
  const when = row.status === 'sent' ? row.sent_at : row.send_at || row.created_at;
  return (
    <li className="border-t border-white/5 first:border-t-0">
      <div role="button" tabIndex={0} aria-expanded={open}
        onClick={() => setOpen((o) => !o)}
        onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); setOpen((o) => !o); } }}
        className="py-3 cursor-pointer min-w-0">
        <div className="flex flex-wrap items-start gap-x-3 gap-y-1">
          <span className="flex-1 min-w-0 text-sm font-semibold text-slate-100 break-words">{row.title}</span>
          <span className={`px-2 py-0.5 rounded-full text-[11px] font-semibold ${badge.cls}`}>{badge.text}</span>
        </div>
        <div className="text-xs text-slate-400 mt-1 break-words">
          {targetLabel(row.target)} · {typeLabel(row.notification_type)} · {fmtYangonDateTime(when)}
        </div>
        <div className="text-xs text-slate-500 mt-1 break-all">by {row.created_by_email}</div>
        {row.status === 'sent' && (
          <div className="text-xs text-slate-300 mt-1">
            {fmtNum(row.total_users)} people · {fmtNum(row.notifications_sent)} in-app · {fmtNum(row.fcm_sent)} pushes · {fmtNum(row.fcm_failed)} failed
          </div>
        )}
        {(row.status === 'failed' || row.status === 'missed') && row.error && (
          <div className="text-xs text-red-300 mt-1 break-words">{row.error}</div>
        )}
        {row.status === 'cancelled' && row.cancelled_by_email && (
          <div className="text-xs text-slate-400 mt-1 break-all">Cancelled by {row.cancelled_by_email}</div>
        )}
        {open && <p className="mt-2 text-sm text-slate-300 whitespace-pre-line break-words">{row.message}</p>}
      </div>
    </li>
  );
}

export default function BroadcastHistory({ token, writable, refreshKey, onChanged }) {
  const askConfirm = useConfirm();
  const notify = useNotify();
  const [scheduled, setScheduled] = useState([]);
  const [items, setItems] = useState([]);
  const [total, setTotal] = useState(0);
  const [loaded, setLoaded] = useState(false);
  const [error, setError] = useState(null);
  const [attempt, setAttempt] = useState(0);
  const [more, setMore] = useState(false);
  const count = useRef(0); // rows on screen, for a reload that keeps them
  count.current = items.length;

  useEffect(() => {
    const controller = new AbortController();
    const limit = Math.min(200, Math.max(PAGE, count.current));
    getBroadcasts(token, 0, limit, controller.signal)
      .then((res) => { setScheduled(res.scheduled); setItems(res.items); setTotal(res.total); setError(null); setLoaded(true); })
      .catch((err) => {
        if (err?.name === 'AbortError') return;
        setError(errorMessage(err, 'Could not load the broadcast history.'));
        setLoaded(true);
      });
    return () => controller.abort();
  }, [token, refreshKey, attempt]);

  const loadMore = async () => {
    setMore(true);
    try {
      const res = await getBroadcasts(token, items.length, PAGE);
      setItems((list) => [...list, ...res.items.filter((r) => !list.some((x) => x.id === r.id))]);
      setTotal(res.total);
    } catch (err) {
      notify('error', errorMessage(err, 'Could not load more broadcasts.'));
    } finally {
      setMore(false);
    }
  };

  const cancel = async (row) => {
    const ok = await askConfirm({
      title: 'Cancel this broadcast?',
      message: `"${row.title}" will not be sent at ${fmtYangonDateTime(row.send_at)} (Yangon).`,
      confirmLabel: 'Cancel broadcast',
      tone: 'danger',
      errorText: 'Could not cancel the broadcast',
      run: async () => {
        try {
          await cancelBroadcast(token, row.id);
        } catch (err) {
          // Already gone out or cancelled elsewhere: the lists are stale, so refresh them.
          if (err instanceof ApiError && (err.status === 409 || err.status === 404)) onChanged();
          throw err;
        }
      },
    });
    if (ok) { notify('success', 'Broadcast cancelled.'); onChanged(); }
  };

  return (
    <div className="mt-8 space-y-6">
      {error && <LoadError message={error} onRetry={() => { setLoaded(false); setAttempt((n) => n + 1); }} />}
      {!loaded && <Spinner />}
      {scheduled.length > 0 && (
        <section className={cardCls} aria-label="Scheduled broadcasts">
          <h3 className="text-base md:text-lg font-bold text-slate-100 mb-3">Scheduled</h3>
          <ul>
            {scheduled.map((r) => <ScheduledRow key={r.id} row={r} writable={writable} onCancel={cancel} />)}
          </ul>
        </section>
      )}
      {loaded && !error && (
        <section className={cardCls} aria-label="Broadcast history">
          <h3 className="text-base md:text-lg font-bold text-slate-100 mb-3">History</h3>
          {items.length === 0 && <p className="text-sm text-slate-400">No broadcasts yet.</p>}
          {items.length > 0 && <ul>{items.map((r) => <HistoryRow key={r.id} row={r} />)}</ul>}
          {items.length > 0 && items.length < total && (
            <div className="mt-3 flex justify-center">
              <button type="button" onClick={loadMore} disabled={more} className={`${btnPlain} flex items-center gap-2`}>
                {more && <RefreshCw size={14} className="animate-spin" />} Load more ({total - items.length} left)
              </button>
            </div>
          )}
        </section>
      )}
    </div>
  );
}

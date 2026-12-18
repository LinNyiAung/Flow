import { useState, useEffect, useRef } from 'react';
import { getBroadcasts, cancelBroadcast, ApiError, errorMessage } from './api';
import { useConfirm, useNotify } from './ui';
import { fmtYangonDateTime } from './yangonTime';
import { targetLabel, typeLabel, fmtNum } from './broadcastShared';
import { Badge, Button, Card, ErrorState, Skeleton } from './kit';

const PAGE = 50;

const STATUS_BADGES = {
  sent: { text: 'Sent', tone: 'jade' },
  cancelled: { text: 'Cancelled', tone: 'grey' },
  missed: { text: 'Missed', tone: 'gold' },
  failed: { text: 'Failed', tone: 'red' },
  sending: { text: 'Sending', tone: 'blue' },
};

function ScheduledRow({ row, writable, onCancel }) {
  return (
    <li className="py-3 border-t border-line-soft first:border-t-0 first:pt-0 last:pb-0">
      <div className="flex flex-wrap items-start justify-between gap-x-3 gap-y-2">
        <div className="min-w-0 flex-1">
          <div className="text-sm font-bold text-ink break-words min-w-0">{row.title}</div>
          <div className="text-xs text-muted mt-1 break-words">
            {targetLabel(row.target)} &middot; {typeLabel(row.notification_type)}
          </div>
          <div className="text-xs text-body mt-1">Sends {fmtYangonDateTime(row.send_at)}</div>
          <div className="text-xs text-muted mt-1 break-all">by {row.created_by_email}</div>
        </div>
        {writable && (
          <Button size="sm" variant="danger" onClick={() => onCancel(row)}>Cancel</Button>
        )}
      </div>
    </li>
  );
}

function HistoryRow({ row }) {
  const [open, setOpen] = useState(false);
  const badge = STATUS_BADGES[row.status] ?? { text: row.status, tone: 'grey' };
  const when = row.status === 'sent' ? row.sent_at : row.send_at || row.created_at;
  return (
    <li className="border-t border-line-soft first:border-t-0 first:pt-0 last:pb-0 -mx-2 px-2 rounded-lg hover:bg-hover">
      <div role="button" tabIndex={0} aria-expanded={open}
        onClick={() => setOpen((o) => !o)}
        onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); setOpen((o) => !o); } }}
        className="py-3 cursor-pointer min-w-0 focus-visible:outline focus-visible:outline-2 focus-visible:outline-jade rounded-lg">
        <div className="flex flex-wrap items-start gap-x-3 gap-y-1">
          <span className="flex-1 min-w-0 text-sm font-bold text-ink break-words">{row.title}</span>
          <Badge tone={badge.tone}>{badge.text}</Badge>
        </div>
        <div className="text-xs text-muted mt-1 break-words">
          {targetLabel(row.target)} &middot; {typeLabel(row.notification_type)} &middot; {fmtYangonDateTime(when)}
        </div>
        <div className="text-xs text-muted mt-1 break-all">by {row.created_by_email}</div>
        {row.status === 'sent' && (
          <div className="text-xs text-body mt-1">
            {fmtNum(row.total_users)} people &middot; {fmtNum(row.notifications_sent)} in-app &middot; {fmtNum(row.fcm_sent)} pushes &middot; {fmtNum(row.fcm_failed)} failed
          </div>
        )}
        {(row.status === 'failed' || row.status === 'missed') && row.error && (
          <div className="text-xs text-red mt-1 break-words">{row.error}</div>
        )}
        {row.status === 'cancelled' && row.cancelled_by_email && (
          <div className="text-xs text-muted mt-1 break-all">Cancelled by {row.cancelled_by_email}</div>
        )}
        {open && <p className="mt-2 mb-0 text-sm text-body whitespace-pre-line break-words">{row.message}</p>}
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
    <div className="flex flex-col gap-6">
      {error && <ErrorState title="Couldn't load this" text={error} onRetry={() => { setLoaded(false); setAttempt((n) => n + 1); }} />}
      {!loaded && (
        <Card>
          <div className="flex flex-col gap-3">
            <Skeleton className="h-4 w-1/3" />
            <Skeleton className="h-3 w-2/3" />
            <Skeleton className="h-3 w-1/2" />
          </div>
        </Card>
      )}
      {scheduled.length > 0 && (
        <Card title="Scheduled">
          <ul className="list-none m-0 p-0" aria-label="Scheduled broadcasts">
            {scheduled.map((r) => <ScheduledRow key={r.id} row={r} writable={writable} onCancel={cancel} />)}
          </ul>
        </Card>
      )}
      {loaded && !error && (
        <Card title="History">
          {items.length === 0 && <p className="m-0 text-sm text-muted">No broadcasts yet.</p>}
          {items.length > 0 && <ul className="list-none m-0 p-0" aria-label="Broadcast history">{items.map((r) => <HistoryRow key={r.id} row={r} />)}</ul>}
          {items.length > 0 && items.length < total && (
            <div className="flex justify-center">
              <Button onClick={loadMore} busy={more}>
                Load more ({total - items.length} left)
              </Button>
            </div>
          )}
        </Card>
      )}
    </div>
  );
}

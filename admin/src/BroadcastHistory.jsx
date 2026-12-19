import { useState, useEffect, useRef } from 'react';
import { Clock } from 'lucide-react';
import { getBroadcasts, cancelBroadcast, ApiError, errorMessage } from './api';
import { useConfirm, useNotify } from './ui';
import { fmtWhen, fmtYangonSchedule } from './yangonTime';
import { fmtCount } from './numbers';
import { targetLabel, typeLabel } from './broadcastShared';
import { Badge, Button, Card, DataTable, ErrorState, Skeleton } from './kit';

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
    <li className="flex flex-wrap items-center gap-x-3.5 gap-y-2 py-3 border-t border-line-soft first:border-t-0 first:pt-0 last:pb-0">
      <span aria-hidden="true" className="flex-shrink-0 w-9 h-9 rounded-full bg-gold-container text-gold inline-flex items-center justify-center">
        <Clock size={18} />
      </span>
      <div className="min-w-0 flex-1 basis-[200px]">
        <div className="text-sm font-bold text-ink break-words min-w-0">{row.title}</div>
        <div className="text-[13px] text-muted mt-0.5 break-words">
          {targetLabel(row.target)} &middot; {fmtYangonSchedule(row.send_at)} &middot; by {row.created_by_email}
        </div>
        <div className="text-xs text-muted mt-0.5">{typeLabel(row.notification_type)}</div>
      </div>
      {writable && (
        <Button size="sm" onClick={() => onCancel(row)}>Cancel</Button>
      )}
    </li>
  );
}

// What a row shows when opened: the message, and for the other results how it went.
function HistoryDetails({ row }) {
  return (
    <div className="flex flex-col gap-1.5 text-sm">
      <p className="m-0 text-body whitespace-pre-line break-words">{row.message}</p>
      {row.status === 'sent' && (
        <div className="text-xs text-body">
          {fmtCount(row.total_users)} people &middot; {fmtCount(row.notifications_sent)} in-app &middot; {fmtCount(row.fcm_sent)} pushes &middot; {fmtCount(row.fcm_failed)} failed
        </div>
      )}
      {(row.status === 'failed' || row.status === 'missed') && row.error && (
        <div className="text-xs text-red break-words">{row.error}</div>
      )}
      {row.status === 'cancelled' && row.cancelled_by_email && (
        <div className="text-xs text-muted break-all">Cancelled by {row.cancelled_by_email}</div>
      )}
    </div>
  );
}

const whenOf = (row) => (row.status === 'sent' ? row.sent_at : row.send_at || row.created_at);
const toOf = (row) => (row.status === 'sent' ? `${targetLabel(row.target)} \u00B7 ${fmtCount(row.total_users)}` : targetLabel(row.target));

/** The title as a button: it opens and closes the row's details. Every status except Sent also shows its badge. */
function TitleToggle({ row, open, onToggle }) {
  const badge = STATUS_BADGES[row.status] ?? { text: row.status, tone: 'grey' };
  return (
    <button type="button" aria-expanded={open} onClick={onToggle}
      className="flex flex-wrap items-center gap-x-2 gap-y-1 min-w-0 max-w-full p-0 border-0 bg-transparent text-left cursor-pointer rounded-md focus-visible:outline focus-visible:outline-2 focus-visible:outline-jade">
      <span className="text-sm font-bold text-ink break-words min-w-0">{row.title}</span>
      {row.status !== 'sent' && <Badge tone={badge.tone}>{badge.text}</Badge>}
    </button>
  );
}

function HistoryTable({ items }) {
  const [openId, setOpenId] = useState(null);
  return (
    <DataTable minWidth={720} aria-label="Broadcast history">
      <thead>
        <tr>
          <th scope="col">When</th>
          <th scope="col">Title</th>
          <th scope="col">To</th>
          <th scope="col">Kind</th>
          <th scope="col">By</th>
        </tr>
      </thead>
      <tbody>
        {items.map((row) => {
          const open = openId === row.id;
          return [
            <tr key={row.id} className="align-top">
              <td className="whitespace-nowrap">{fmtWhen(whenOf(row))}</td>
              <td><TitleToggle row={row} open={open} onToggle={() => setOpenId(open ? null : row.id)} /></td>
              <td className="whitespace-nowrap">{toOf(row)}</td>
              <td className="whitespace-nowrap">{typeLabel(row.notification_type)}</td>
              <td className="break-all">{row.created_by_email}</td>
            </tr>,
            open && (
              <tr key={`${row.id}-details`}>
                <td colSpan={5}><HistoryDetails row={row} /></td>
              </tr>
            ),
          ];
        })}
      </tbody>
    </DataTable>
  );
}

// Phones: one card per broadcast (a table would scroll sideways).
function HistoryCard({ row }) {
  const [open, setOpen] = useState(false);
  return (
    <li className="flex flex-col gap-1 py-3 border-t border-line-soft first:border-t-0 first:pt-0 last:pb-0 min-w-0">
      <TitleToggle row={row} open={open} onToggle={() => setOpen((o) => !o)} />
      <div className="text-xs text-muted break-words">{toOf(row)} &middot; {typeLabel(row.notification_type)} &middot; {fmtWhen(whenOf(row))}</div>
      <div className="text-xs text-muted break-all">by {row.created_by_email}</div>
      {open && <div className="mt-1"><HistoryDetails row={row} /></div>}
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
      message: `\u201C${row.title}\u201D to ${targetLabel(row.target)} on ${fmtYangonSchedule(row.send_at)} (Yangon time) will not be sent. You can schedule it again later.`,
      confirmLabel: 'Cancel broadcast',
      cancelLabel: 'Keep it',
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
        <Card title="Scheduled" subtitle={`${scheduled.length} waiting to go out`}>
          <ul className="list-none m-0 p-0" aria-label="Scheduled broadcasts">
            {scheduled.map((r) => <ScheduledRow key={r.id} row={r} writable={writable} onCancel={cancel} />)}
          </ul>
        </Card>
      )}
      {loaded && !error && (
        <Card title="History" subtitle={total > 0 ? `${fmtCount(total)} ${total === 1 ? 'broadcast' : 'broadcasts'}` : undefined}>
          {items.length === 0 && <p className="m-0 text-sm text-muted">No broadcasts yet.</p>}
          {items.length > 0 && (
            <>
              <div className="hidden md:block -mx-5 -mb-1"><HistoryTable items={items} /></div>
              <ul className="md:hidden list-none m-0 p-0" aria-label="Broadcast history">{items.map((r) => <HistoryCard key={r.id} row={r} />)}</ul>
            </>
          )}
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

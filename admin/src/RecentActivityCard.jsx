import { useEffect, useState } from 'react';
import { Activity } from 'lucide-react';
import { errorMessage, getAdminLogs } from './api';
import { activitySentence, logQuery } from './activityShared';
import { emailInitials } from './people';
import { fmtAgo, fmtClockSeconds } from './yangonTime';
import { Button, Card, EmptyState, ErrorState, Skeleton } from './kit';

const HOW_MANY = 5;

/**
 * "Recent admin activity" on the Overview: the newest five changes admins made. Super admin only (the parent mounts
 * it only for them), because it reads the Activity log, which shows full emails. Loads again when `reloadKey` changes.
 */
const RecentActivityCard = ({ token, reloadKey = 0, onNavigate }) => {
  const [retry, setRetry] = useState(0);
  const [state, setState] = useState({ key: null, rows: [], error: null });
  const key = `${reloadKey}|${retry}`;

  useEffect(() => {
    const controller = new AbortController();
    getAdminLogs(token, logQuery({ pageSize: HOW_MANY, kind: 'changes' }), controller.signal)
      .then((rows) => setState({ key, rows: Array.isArray(rows) ? rows.slice(0, HOW_MANY) : [], error: null }))
      .catch((err) => {
        if (err?.name === 'AbortError') return;
        console.error(err);
        setState({ key, rows: [], error: errorMessage(err, 'Could not load the recent activity') });
      });
    return () => controller.abort();
  }, [token, key]);

  const loading = state.key !== key; // an older answer never shows for a newer reload
  const now = new Date();

  return (
    <Card
      title="Recent admin activity"
      subtitle="The latest changes admins made"
      actions={<Button size="sm" onClick={() => onNavigate('logs')}>Activity log</Button>}
    >
      {loading ? (
        <div aria-busy="true" aria-label="Loading recent activity" className="flex flex-col gap-3">
          {Array.from({ length: 3 }, (_, i) => (
            <div key={i} className="flex items-center gap-3">
              <Skeleton className="w-8 h-8 !rounded-full flex-shrink-0" />
              <div className="flex-1 min-w-0 flex flex-col gap-1.5">
                <Skeleton className="h-3 w-2/5" />
                <Skeleton className="h-3 w-3/5" />
              </div>
            </div>
          ))}
        </div>
      ) : state.error ? (
        <ErrorState title="Couldn't load the recent activity." text={state.error} onRetry={() => setRetry((n) => n + 1)} />
      ) : state.rows.length === 0 ? (
        <EmptyState icon={Activity} title="No admin activity yet." />
      ) : (
        <ul className="list-none m-0 p-0 flex flex-col">
          {state.rows.map((log) => {
            const s = activitySentence(log);
            return (
              <li key={log.id} className="flex items-start gap-3 py-3 border-b border-line-soft first:pt-0 last:border-b-0 last:pb-0">
                <span aria-hidden="true" className="w-8 h-8 rounded-full bg-line-soft text-body inline-flex items-center justify-center text-[11px] font-extrabold flex-shrink-0">
                  {emailInitials(log.admin_email)}
                </span>
                <div className="flex-1 min-w-0">
                  <div className="text-sm text-ink break-words">
                    <b className="break-all">{s.who}</b> <span className="text-body">{s.action}</span>
                  </div>
                  {s.on && <div title={s.on} className="text-[13px] text-muted truncate">{s.on}</div>}
                  {/* Under the text, not beside it: the card often sits in the narrow side column. */}
                  <div title={fmtClockSeconds(log.timestamp)} className="mt-0.5 text-xs font-semibold text-muted">
                    {fmtAgo(log.timestamp, now)}
                  </div>
                </div>
              </li>
            );
          })}
        </ul>
      )}
    </Card>
  );
};

export default RecentActivityCard;

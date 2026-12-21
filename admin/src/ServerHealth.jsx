import { useEffect, useState } from 'react';
import { ArrowRight, HeartPulse } from 'lucide-react';
import { errorMessage, getHealth } from './api';
import { fmtAgo, fmtWhen } from './yangonTime';
import {
  bytesText, databaseTone, diskTone, migrationText, thingsRows, toneBadge, toneLabel, uptimeText,
} from './healthShared';
import MailCard from './MailCard';
import { Badge, Button, Card, DataTable, EmptyState, ErrorState, PageHeader, ReloadButton, Skeleton, StatCard } from './kit';

const NOT_READ = 'Could not be read right now';

/** A health card: its title with a Fine / Watch / Problem badge, a big value and a note. */
const HealthCard = ({ title, tone, value, note }) => (
  <StatCard
    label={<span className="flex flex-wrap items-center justify-between gap-x-2 gap-y-1"><span className="min-w-0">{title}</span><Badge tone={toneBadge(tone)}>{toneLabel(tone)}</Badge></span>}
    value={value}
    note={note}
  />
);

const unreadable = (part) => !part || part.error;

const LoadingCards = () => (
  <div aria-busy="true" aria-label="Loading server health" className="grid gap-3 grid-cols-1 sm:grid-cols-2 xl:grid-cols-4">
    {Array.from({ length: 4 }, (_, i) => (
      <StatCard key={i} label={<Skeleton className="h-3 w-20" />} value={<Skeleton className="h-7 w-24" />} note={<Skeleton className="h-3 w-32" />} />
    ))}
  </div>
);

/**
 * Server health (super admin only; the parent mounts it only for them): is the server healthy, and did anything get
 * stuck. Every part of the answer stands on its own, so one that could not be read shows a note and the rest still show.
 * `onNavigate(tab)` opens the page a "Things that need a look" row points to.
 */
const ServerHealth = ({ token, onNavigate }) => {
  const [reloadKey, setReloadKey] = useState(0);
  const [state, setState] = useState({ key: null, data: null, error: null });
  const loading = state.key !== reloadKey;

  useEffect(() => {
    const ctl = new AbortController();
    getHealth(token, ctl.signal)
      .then((res) => setState({ key: reloadKey, data: res, error: null }))
      .catch((err) => {
        if (ctl.signal.aborted) return;
        console.error(err);
        setState((s) => ({ key: reloadKey, data: s.data, error: errorMessage(err, 'Failed to load the server health') }));
      });
    return () => ctl.abort();
  }, [token, reloadKey]);

  const reload = () => setReloadKey((k) => k + 1);
  const h = state.data;
  const firstLoad = loading && !h;
  const failedFirst = !!state.error && !h;   // never loaded: show the error alone

  const { server, database, disk, memory, load, scheduler } = h || {};
  const rows = h ? thingsRows(h) : [];
  const restarts = Array.isArray(server?.restarts) ? server.restarts : [];

  return (
    <div className="animate-slideIn flex flex-col gap-6">
      <PageHeader
        group="Owner"
        title="Server health"
        description="Is the server healthy, and did anything get stuck? Only super admins see this page."
        actions={<ReloadButton onClick={reload} loading={loading} />}
      />

      {state.error && <ErrorState title={state.error} onRetry={reload} />}

      {!failedFirst && (<>
      {firstLoad ? (
        <LoadingCards />
      ) : h ? (
        <div className="grid gap-3 grid-cols-1 sm:grid-cols-2 xl:grid-cols-4">
          <HealthCard
            title="API"
            tone={unreadable(server) ? null : 'fine'}
            value={unreadable(server) ? 'Not known' : uptimeText(server.uptime_s)}
            note={unreadable(server) ? NOT_READ : `Started ${fmtWhen(server.started_at)} \u00b7 version ${server.commit || 'unknown'}`}
          />
          <HealthCard
            title="Database"
            tone={databaseTone(database)}
            value={unreadable(database) ? 'Not known' : database.size_bytes == null ? 'Measuring size' : bytesText(database.size_bytes)}
            note={unreadable(database) ? NOT_READ
              : `Answered in ${database.ping_ms} ms \u00b7 ${database.connections} connections \u00b7 ${migrationText(database)}`}
          />
          <HealthCard
            title="Disk"
            tone={disk && !disk.error ? (disk.tone || diskTone(disk.pct)) : null}
            value={disk && !disk.error ? `${bytesText(disk.used)} of ${bytesText(disk.total)}` : 'Not available'}
            note={disk && !disk.error ? `${disk.pct}% used \u00b7 ${bytesText(disk.free)} free` : (disk?.error ? NOT_READ : 'Not available on this server')}
          />
          <HealthCard
            title="Memory"
            tone={memory && !memory.error ? memory.tone ?? null : null}
            value={memory && !memory.error && memory.available != null ? `${bytesText(memory.total - memory.available)} of ${bytesText(memory.total)}` : 'Not available'}
            note={memory === null ? 'Not available on this server'
              : memory?.error ? NOT_READ
                : memory.available == null ? 'The server does not say how much is free'
                  : memory.swap_total > 0 ? `Swap ${bytesText(memory.swap_used)} of ${bytesText(memory.swap_total)}` : 'No swap'}
          />
        </div>
      ) : null}

      {h && (
        <p className="m-0 text-[13px] text-muted break-words">
          {unreadable(scheduler) ? `Scheduler: ${NOT_READ.toLowerCase()}.`
            : `Scheduler: ${scheduler.running ? 'running' : 'not running'}${scheduler.minute_job_last_at ? `, last minute check ${fmtAgo(scheduler.minute_job_last_at)}` : ''}.`}
          {load && !load.error ? ` Load: ${load.one} (1 min), ${load.five} (5 min) on ${load.cpus} CPUs.` : ''}
          {h.checked_at ? ` Checked ${fmtWhen(h.checked_at)}.` : ''}
        </p>
      )}

      <Card padded={false} title="Things that need a look" subtitle="Each row says how that part is doing right now.">
        {firstLoad ? (
          <div aria-busy="true" aria-label="Loading" className="px-5 pb-5 flex flex-col gap-3">
            {Array.from({ length: 4 }, (_, i) => <Skeleton key={i} className="h-4 w-3/4" />)}
          </div>
        ) : rows.length === 0 ? (
          <div className="px-5 pb-5"><EmptyState icon={HeartPulse} title="Nothing to show" /></div>
        ) : (
          <ul className="list-none m-0 p-0 flex flex-col">
            {rows.map((row) => (
              <li key={row.key} className="flex flex-wrap items-center gap-x-4 gap-y-2 px-5 py-3.5 border-b border-line-soft last:border-b-0">
                <div className="flex-1 basis-[240px] min-w-0">
                  <b className="block text-sm text-ink break-words">{row.label}</b>
                  <span className="block text-[13px] text-muted break-words">{row.text}</span>
                </div>
                <Badge tone={toneBadge(row.tone)}>{toneLabel(row.tone)}</Badge>
                {row.tab && onNavigate && (
                  <Button size="sm" variant="ghost" onClick={() => onNavigate(row.tab)}>
                    Open <ArrowRight size={14} aria-hidden="true" />
                  </Button>
                )}
              </li>
            ))}
          </ul>
        )}
      </Card>

      {h && <MailCard token={token} mail={h.email} onDone={reload} />}

      <Card padded={false} title="Restarts" subtitle="Each deploy restarts the server.">
        {firstLoad ? (
          <div aria-busy="true" aria-label="Loading" className="px-5 pb-5 flex flex-col gap-3">
            {Array.from({ length: 3 }, (_, i) => <Skeleton key={i} className="h-4 w-2/3" />)}
          </div>
        ) : unreadable(server) ? (
          <div className="px-5 pb-5"><EmptyState icon={HeartPulse} title={NOT_READ} /></div>
        ) : restarts.length === 0 ? (
          <div className="px-5 pb-5"><EmptyState icon={HeartPulse} title="No restarts recorded yet" /></div>
        ) : (
          <DataTable minWidth={480} aria-label="Restarts">
            <thead>
              <tr><th>When</th><th>Version</th><th>Database version</th></tr>
            </thead>
            <tbody>
              {restarts.map((r, i) => (
                <tr key={`${r.started_at}-${i}`}>
                  <td className="whitespace-nowrap">{fmtWhen(r.started_at)}</td>
                  <td className="font-mono text-[13px] break-all">{r.commit || 'unknown'}</td>
                  <td className="font-mono text-[13px] break-all">{r.migration || 'unknown'}</td>
                </tr>
              ))}
            </tbody>
          </DataTable>
        )}
      </Card>
      </>)}
    </div>
  );
};

export default ServerHealth;

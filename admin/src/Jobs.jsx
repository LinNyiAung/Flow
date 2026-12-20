import { useEffect, useRef, useState } from 'react';
import { AlertTriangle, CalendarClock, Play, X } from 'lucide-react';
import { errorMessage, getJobRuns, getJobs, runJobNow } from './api';
import { actionErrorMessage } from './refusals';
import { useConfirm, useNotify } from './ui';
import { fmtWhen } from './yangonTime';
import { uptimeText } from './healthShared';
import {
  clockText, dayText, durationText, failedTimesText, finishText, healthyCount, nextRunText, notRunnableReason,
  problemBanner, statusText, statusTone, triggerText,
} from './jobsShared';
import { Badge, Button, Card, DataTable, EmptyState, ErrorState, PageHeader, ReloadButton, Skeleton, StatCard } from './kit';

const POLL_MS = 2000;            // after Run now, look again this often...
const POLL_MAX_MS = 120000;      // ...for at most this long
const REQUEST_MS = 10000;        // one look is cut off after this long
const RUNS_SHOWN = 24;

/** A run's result: its badge and, under it on a phone or beside it on a desktop, the summary or the error. */
const Result = ({ run, running }) => {
  if (running) return <Badge tone="blue">Running</Badge>;
  if (!run) return <span className="text-muted">No run yet</span>;
  const note = run.status === 'failed' || run.status === 'interrupted' ? run.error || run.summary : run.summary;
  return (
    <span className="inline-flex flex-wrap items-center gap-x-2 gap-y-1 min-w-0">
      <Badge tone={statusTone(run.status)}>{statusText(run.status)}</Badge>
      {note && <span className="text-[13px] text-body break-words min-w-0">{note}</span>}
    </span>
  );
};

/** Run now, or (for a job that only runs on its own) the words why not. */
const RunCell = ({ job, busyId, onRun }) => {
  if (!job.run_now) return <span className="text-[13px] text-muted">{notRunnableReason(job)}</span>;
  const running = job.running || busyId === job.id;
  return (
    <Button size="sm" icon={Play} busy={running} disabled={busyId !== null && busyId !== job.id} onClick={() => onRun(job)}>
      Run now
    </Button>
  );
};

const LoadingRows = () => (
  <div aria-busy="true" aria-label="Loading jobs" className="flex flex-col">
    {Array.from({ length: 6 }, (_, i) => (
      <div key={i} className="flex items-center gap-3 px-5 py-4 border-b border-line-soft last:border-b-0">
        <div className="flex-1 min-w-0 flex flex-col gap-1.5">
          <Skeleton className="h-3 w-2/5 max-w-[260px]" />
          <Skeleton className="h-3 w-3/5 max-w-[360px]" />
        </div>
        <Skeleton className="h-8 w-24 !rounded-full" />
      </div>
    ))}
  </div>
);

/** The last runs of one job (24), newest first. */
const RunsCard = ({ token, job, onClose }) => {
  const [reloadKey, setReloadKey] = useState(0);
  const key = `${job.id}|${reloadKey}`;
  const [state, setState] = useState({ key: null, items: [], error: null });
  const loading = state.key !== key;

  useEffect(() => {
    const ctl = new AbortController();
    getJobRuns(token, job.id, RUNS_SHOWN, ctl.signal)
      .then((res) => setState({ key, items: Array.isArray(res?.items) ? res.items : [], error: null }))
      .catch((err) => {
        if (ctl.signal.aborted) return;
        console.error(err);
        setState({ key, items: [], error: actionErrorMessage(err, errorMessage(err, 'Failed to load the runs')) });
      });
    return () => ctl.abort();
  }, [token, job.id, key]);

  return (
    <Card
      padded={false}
      title={`Last runs: ${job.name}`}
      subtitle={`The last ${RUNS_SHOWN} runs, newest first. Times are Yangon time.`}
      actions={(
        <>
          <ReloadButton onClick={() => setReloadKey((k) => k + 1)} loading={loading} />
          <Button size="sm" icon={X} onClick={onClose}>Close</Button>
        </>
      )}
    >
      {loading ? (
        <LoadingRows />
      ) : state.error ? (
        <div className="px-5 pb-5"><ErrorState title={state.error} onRetry={() => setReloadKey((k) => k + 1)} /></div>
      ) : state.items.length === 0 ? (
        <div className="px-5 pb-5"><EmptyState icon={CalendarClock} title="No runs recorded yet" text="Runs are kept for 14 days." /></div>
      ) : (
        <>
          <div className="hidden md:block">
            <DataTable minWidth={720} aria-label={`Last runs of ${job.name}`}>
              <thead>
                <tr><th>Started</th><th>How</th><th>Result</th><th>Took</th></tr>
              </thead>
              <tbody>
                {state.items.map((run) => (
                  <tr key={run.id}>
                    <td className="whitespace-nowrap">{fmtWhen(run.started_at)}</td>
                    <td className="whitespace-nowrap">{triggerText(run)}</td>
                    <td><Result run={run} /></td>
                    <td className="whitespace-nowrap">{durationText(run.duration_ms)}</td>
                  </tr>
                ))}
              </tbody>
            </DataTable>
          </div>
          <ul className="md:hidden list-none m-0 p-0 flex flex-col">
            {state.items.map((run) => (
              <li key={run.id} className="px-5 py-3.5 border-b border-line-soft last:border-b-0 flex flex-col gap-1.5 min-w-0">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <b className="text-sm text-ink">{fmtWhen(run.started_at)}</b>
                  <span className="text-[13px] text-muted">{triggerText(run)} {'\u00b7'} {durationText(run.duration_ms)}</span>
                </div>
                <Result run={run} />
              </li>
            ))}
          </ul>
        </>
      )}
    </Card>
  );
};

/**
 * Background jobs (super admin only; the parent mounts it only for them): every scheduled job with its last run, result,
 * time taken and next run, the people's local jobs, a job's last runs, and Run now for the jobs that may be run by hand.
 */
const Jobs = ({ token }) => {
  const askConfirm = useConfirm();
  const notify = useNotify();
  const [reloadKey, setReloadKey] = useState(0);
  const [state, setState] = useState({ key: null, data: null, error: null, at: null });
  const [selected, setSelected] = useState(null);    // the job id whose runs are open
  const [pending, setPending] = useState(null);      // { id, name, prevRunId } while a Run now is being watched
  const [gaveUp, setGaveUp] = useState(false);       // the 2-minute watch ran out; Reload starts it afresh
  const runsRef = useRef(null);

  const loading = state.key !== reloadKey;
  const data = state.data;
  const jobs = data?.jobs || [];

  useEffect(() => {
    const ctl = new AbortController();
    getJobs(token, ctl.signal)
      .then((res) => setState({ key: reloadKey, data: res, error: null, at: new Date() }))
      .catch((err) => {
        if (ctl.signal.aborted) return;
        console.error(err);
        setState((s) => ({ key: reloadKey, data: s.data, error: errorMessage(err, 'Failed to load the jobs'), at: s.at }));
      });
    return () => ctl.abort();
  }, [token, reloadKey]);

  // Watch while a Run now is waiting, or while any job shows as running (a reload, or coming back to the tab, in the
  // middle of a run): look every 2 s, for at most 2 minutes, until the manual run has finished (then say how it went)
  // or no job is running any more. Each request is cut off after 10 s so a hung one can't hold the buttons.
  const anyRunning = jobs.some((j) => j.running);
  const watching = !gaveUp && (pending !== null || anyRunning);
  const pendingRef = useRef(pending);
  useEffect(() => { pendingRef.current = pending; }, [pending]);
  const pendingId = pending ? pending.id : null;
  useEffect(() => {
    if (!watching) return undefined;
    let stopped = false;
    let inFlight = false;
    let ctl = null;
    const deadline = Date.now() + POLL_MAX_MS;
    let timer = null;
    const stop = () => { stopped = true; clearInterval(timer); if (ctl) ctl.abort(); };
    timer = setInterval(async () => {
      if (stopped) return;
      if (!inFlight) {
        inFlight = true;
        ctl = new AbortController();
        const cut = setTimeout(() => ctl.abort(), REQUEST_MS);
        try {
          const fresh = await getJobs(token, ctl.signal);
          if (stopped) return;
          setState((s) => ({ ...s, data: fresh, at: new Date() }));
          const want = pendingRef.current;
          if (want) {
            const job = (fresh.jobs || []).find((j) => j.id === want.id);
            const run = job?.last_run;
            if (run && run.trigger === 'manual' && run.id !== want.prevRunId && run.status !== 'running' && !job.running) {
              stop();
              setPending(null);
              const result = finishText(want.name, run);
              notify(result.kind, result.text);
              return;
            }
          }
        } catch (err) {
          if (!stopped) console.error(err);   // a missed poll is not the end: keep looking until the deadline
        } finally {
          clearTimeout(cut);
          inFlight = false;
        }
      }
      if (!stopped && Date.now() >= deadline) {
        stop();
        setGaveUp(true);
        const want = pendingRef.current;
        if (want) {
          setPending(null);
          notify('info', `${want.name} is taking longer than 2 minutes. Reload in a moment to see how it went.`);
        }
      }
    }, POLL_MS);
    return () => stop();
  }, [watching, pendingId, token, notify]);

  const reload = () => { setGaveUp(false); setReloadKey((k) => k + 1); };

  const handleRun = async (job) => {
    if (pending) return;   // one Run now at a time
    const prevRunId = job.last_run?.id ?? null;
    let refused = false;
    const done = await askConfirm({
      title: `Run ${job.name} now?`,
      message: 'It does what its next scheduled run would do.',
      confirmLabel: 'Run now',
      tone: 'warning',
      errorText: 'Could not start the job',
      run: async () => {
        try {
          await runJobNow(token, job.id);
        } catch (err) {
          refused = true;
          throw new Error(actionErrorMessage(err, 'Could not start the job'));
        }
      },
    });
    if (done) {
      setGaveUp(false);
      setPending({ id: job.id, name: job.name, prevRunId });
      notify('info', `${job.name} is running. The result shows here when it finishes.`);
    } else if (refused) {
      reload();   // a refusal (it was already running, say) means the page is out of date; cancelling changes nothing
    }
  };

  const openRuns = (job) => {
    setSelected(job.id);
    requestAnimationFrame(() => runsRef.current?.scrollIntoView?.({ behavior: 'smooth', block: 'nearest' }));
  };

  const banner = problemBanner(jobs);
  const healthy = healthyCount(jobs);
  const failedTotal = jobs.reduce((sum, j) => sum + (Number(j.failed_24h) || 0), 0);
  const busyId = pending ? pending.id : null;
  const selectedJob = jobs.find((j) => j.id === selected) || null;
  const server = data?.server;
  const uptimeSeconds = server?.started_at && state.at ? (state.at.getTime() - new Date(server.started_at).getTime()) / 1000 : null;
  const firstLoad = loading && !data;
  const failedFirst = !!state.error && !data;   // never loaded: show the error alone, not zeros that look healthy

  return (
    <div className="animate-slideIn flex flex-col gap-6">
      <PageHeader
        group="Owner"
        title="Background jobs"
        description="The work the server does on its own: plan expiry, reminders, scheduled broadcasts, insights. See when each last ran and run one now if needed."
        actions={<ReloadButton onClick={reload} loading={loading} />}
      />

      {state.error && <ErrorState title={state.error} onRetry={reload} />}

      {!failedFirst && (<>
      {banner && (
        <div role="alert" className="flex flex-wrap items-center gap-3 px-4 py-3.5 rounded-[14px] bg-red-container text-red-deep">
          <AlertTriangle size={20} aria-hidden="true" className="flex-shrink-0 text-red" />
          <div className="flex-1 basis-[280px] min-w-0 flex flex-col gap-0.5">
            <b className="text-sm break-words">{banner.job.name}: {banner.failed ? failedTimesText(banner.failed) : 'its last run failed'}</b>
            <span className="text-[13px] break-words">
              {banner.error ? `${banner.error} ` : ''}Failures of the people&apos;s local jobs try again on the next run by themselves.
            </span>
          </div>
          <Button size="sm" onClick={() => openRuns(banner.job)}>See runs</Button>
        </div>
      )}

      <div className="grid gap-3 grid-cols-1 sm:grid-cols-2 lg:grid-cols-4">
        {firstLoad ? (
          Array.from({ length: 4 }, (_, i) => (
            <StatCard key={i} label={<Skeleton className="h-3 w-16" />} value={<Skeleton className="h-7 w-20" />} />
          ))
        ) : (
          <>
            <StatCard label="Jobs" value={jobs.length}
              note={`Plus ${(data?.local_jobs || []).length} jobs run for each person or book`} />
            <StatCard label="Healthy" value={`${healthy.ok} of ${healthy.total}`}
              note={healthy.ok === healthy.total ? "Every job's last run went well" : `${healthy.total - healthy.ok} without a good last run`} />
            <StatCard label="Failed in 24 h" value={failedTotal}
              note={banner ? `${banner.job.name}, ${banner.failed}` : 'Nothing failed'} />
            <StatCard label="Server" value={uptimeSeconds === null ? '\u2014' : uptimeText(uptimeSeconds)}
              note={server?.started_at ? `Last restart ${fmtWhen(server.started_at)}${server.scheduler_running ? '' : '. The scheduler is not running'}` : undefined} />
          </>
        )}
      </div>

      <Card padded={false} title="Scheduled jobs" subtitle="Times are Yangon time. People's local jobs run in each person's own time zone.">
        {firstLoad ? (
          <LoadingRows />
        ) : jobs.length === 0 ? (
          <div className="px-5 pb-5"><EmptyState icon={CalendarClock} title="No jobs found" text="The server did not list any scheduled jobs." /></div>
        ) : (
          <>
            <div className="hidden md:block">
              <DataTable minWidth={900} aria-label="Scheduled jobs">
                <thead>
                  <tr><th>Job</th><th>Runs in 24 h</th><th>Last run</th><th>Result</th><th>Took</th><th>Next run</th><th>Run now</th></tr>
                </thead>
                <tbody>
                  {jobs.map((job) => (
                    <tr key={job.id}>
                      <td className="max-w-[260px]">
                        <button type="button" onClick={() => openRuns(job)} aria-label={`Show the last runs of ${job.name}`}
                          className="p-0 border-0 bg-transparent text-left font-bold text-ink hover:text-jade break-words cursor-pointer">
                          {job.name}
                        </button>
                        <div className="text-xs font-medium text-muted">{job.schedule}</div>
                      </td>
                      <td>{job.runs_24h}</td>
                      <td className="whitespace-nowrap">{job.last_run ? fmtWhen(job.last_run.started_at) : '\u2014'}</td>
                      <td className="max-w-[280px]"><Result run={job.last_run} running={job.running} /></td>
                      <td className="whitespace-nowrap">{durationText(job.last_run?.duration_ms)}</td>
                      <td className="whitespace-nowrap">{nextRunText(job.next_run_at)}</td>
                      <td className="max-w-[200px]"><RunCell job={job} busyId={busyId} onRun={handleRun} /></td>
                    </tr>
                  ))}
                </tbody>
              </DataTable>
            </div>
            <ul className="md:hidden list-none m-0 p-0 flex flex-col">
              {jobs.map((job) => (
                <li key={job.id} className="px-5 py-4 border-b border-line-soft last:border-b-0 flex flex-col gap-2 min-w-0">
                  <div className="min-w-0">
                    <button type="button" onClick={() => openRuns(job)} aria-label={`Show the last runs of ${job.name}`}
                      className="p-0 border-0 bg-transparent text-left text-[15px] font-bold text-ink break-words cursor-pointer">
                      {job.name}
                    </button>
                    <div className="text-xs font-medium text-muted">{job.schedule} {'\u00b7'} {job.runs_24h} runs in 24 h</div>
                  </div>
                  <Result run={job.last_run} running={job.running} />
                  <div className="text-[13px] text-muted">
                    Last run: {job.last_run ? `${fmtWhen(job.last_run.started_at)} (${durationText(job.last_run.duration_ms)})` : '\u2014'}
                    <br />Next run: {nextRunText(job.next_run_at)}
                  </div>
                  <div><RunCell job={job} busyId={busyId} onRun={handleRun} /></div>
                </li>
              ))}
            </ul>
          </>
        )}
      </Card>

      {selectedJob && (
        <div ref={runsRef} className="scroll-mt-4">
          <RunsCard key={selectedJob.id} token={token} job={selectedJob} onClose={() => setSelected(null)} />
        </div>
      )}

      <Card padded={false} title="People's local jobs" subtitle="Each runs once a day at the time set in Numbers & times, in the person's own time.">
        {firstLoad ? (
          <LoadingRows />
        ) : (data?.local_jobs || []).length === 0 ? (
          <div className="px-5 pb-5"><EmptyState icon={CalendarClock} title="No local jobs" /></div>
        ) : (
          <DataTable minWidth={520} aria-label="People's local jobs">
            <thead>
              <tr><th>Job</th><th>Time</th><th>Done in 24 h</th><th>Failed attempts in 24 h</th></tr>
            </thead>
            <tbody>
              {data.local_jobs.map((lj) => (
                <tr key={lj.id}>
                  <td className="max-w-[260px]">
                    <div className="font-bold text-ink break-words">{lj.name}</div>
                    {lj.day && <div className="text-xs font-medium text-muted">{dayText(lj)}</div>}
                  </td>
                  <td className="whitespace-nowrap">{clockText(lj.time)}</td>
                  <td>{lj.done_24h}</td>
                  <td className={lj.failed_24h ? 'font-bold text-red' : undefined}>{lj.failed_24h}</td>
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

export default Jobs;

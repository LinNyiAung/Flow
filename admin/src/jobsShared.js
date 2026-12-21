// Pure helpers for the Background jobs page: words and tones for a run's status, durations, next-run times (Yangon),
// and the numbers on the stat cards. The server sends times as ISO UTC strings.
import { dayKey, fmtDayMonth, fmtTime } from './yangonTime';

const NO_VALUE = '\u2014';

const TONES = {
  ok: 'jade', problem: 'gold', skipped: 'gold', missed: 'gold', interrupted: 'gold', failed: 'red', running: 'blue',
};
const TEXTS = {
  ok: 'Done', problem: 'Some failed', failed: 'Failed', skipped: 'Skipped', missed: 'Missed', interrupted: 'Interrupted',
  running: 'Running',
};

/** The Badge tone of a run status: ok jade; problem, skipped, missed, interrupted gold; failed red; running blue; else grey. */
export const statusTone = (status) => TONES[status] || 'grey';

/** The words for a run status. */
export const statusText = (status) => TEXTS[status] || (status ? String(status) : NO_VALUE);

/** "0.1 s", "41 s", "2 min 5 s"; a dash when the run has no duration (not finished). */
export const durationText = (ms) => {
  if (typeof ms !== 'number' || !Number.isFinite(ms) || ms < 0) return NO_VALUE;
  if (ms < 10000) return `${(ms / 1000).toFixed(1)} s`;
  const seconds = Math.round(ms / 1000);
  if (seconds < 60) return `${seconds} s`;
  const minutes = Math.floor(seconds / 60);
  const rest = seconds % 60;
  return rest ? `${minutes} min ${rest} s` : `${minutes} min`;
};

/** A job's next run on the Yangon clock: "11:43 AM" today, "Tomorrow, 3:15 AM", else "18 Dec, 3:15 AM". `now` is for tests. */
export const nextRunText = (iso, now = new Date()) => {
  if (!iso || Number.isNaN(new Date(iso).getTime())) return NO_VALUE;
  const key = dayKey(iso);
  if (key === dayKey(now)) return fmtTime(iso);
  if (key === dayKey(new Date(now.getTime() + 86400000))) return `Tomorrow, ${fmtTime(iso)}`;
  return `${fmtDayMonth(iso)}, ${fmtTime(iso)}`;
};

/** "n of m jobs went well": a job counts when its last run is ok or still running. A job that never ran counts in the total only. */
export const healthyCount = (jobs) => {
  const list = Array.isArray(jobs) ? jobs : [];
  const ok = list.filter((j) => j?.last_run && (j.last_run.status === 'ok' || j.last_run.status === 'running')).length;
  return { ok, total: list.length };
};

/**
 * The red banner: of the jobs failing now (`failing`, the alert rule's own test: their last runs all went wrong), the
 * one that failed most in 24 h, as { job, failed, error }; null when no job is failing (a run that went wrong earlier
 * only shows in the counts). `error` is the last run's error (or its summary).
 */
export const problemBanner = (jobs) => {
  let worst = null;
  for (const job of Array.isArray(jobs) ? jobs : []) {
    if (job?.failing !== true) continue;
    const failed = Number(job?.failed_24h) || 0;
    if (!worst || failed > worst.failed) worst = { job, failed };
  }
  if (!worst) return null;
  const last = worst.job.last_run;
  const error = last?.error || (last && (last.status === 'problem' || last.status === 'failed') ? last.summary : null) || null;
  return { job: worst.job, failed: worst.failed, error };
};

/** The "when" of a people's local job: "1st only", "Mondays" or "Every day". */
export const dayText = (local) => {
  const day = local?.day;
  if (!day) return 'Every day';
  return /^\d/.test(day) ? `${day} only` : `${day}s`;
};

/** "failed 3 times in 24 h" / "failed once in 24 h". */
export const failedTimesText = (n) => (n === 1 ? 'failed once in 24 h' : `failed ${n} times in 24 h`);

/** Why a job has no Run now button, in a few plain words. Null for a job that can be run now. */
export const notRunnableReason = (job) => {
  if (!job || job.run_now) return null;
  if (job.id === 'purge_held_accounts') return 'Removes accounts for good, so it only runs on its own.';
  if (job.id === 'local_insights_tick') return 'Uses the paid AI, so it only runs on its own.';
  return 'Runs on its own';
};

/** "09:00" -> "9:00 AM", "18:30" -> "6:30 PM"; a dash for anything else. (A local job's time is each person's own clock.) */
export const clockText = (hhmm) => {
  const m = /^(\d{1,2}):(\d{2})$/.exec(String(hhmm || ''));
  if (!m) return NO_VALUE;
  const h = Number(m[1]);
  return `${h % 12 || 12}:${m[2]} ${h < 12 ? 'AM' : 'PM'}`;
};

/** What to tell the admin when a Run now they started has ended: { kind: 'success' | 'error' | 'info', text }. */
export const finishText = (name, run) => {
  const detail = run?.summary ? `: ${run.summary}` : '';
  switch (run?.status) {
    case 'ok': return { kind: 'success', text: `${name} finished: ${run.summary || 'done'}` };
    case 'failed': return { kind: 'error', text: `${name} failed: ${run.error || 'no reason was recorded'}` };
    case 'problem': return { kind: 'info', text: `${name} finished, but some of it failed${detail}` };
    case 'skipped': return { kind: 'info', text: `${name} was skipped because it was still running from before` };
    case 'missed': return { kind: 'info', text: `${name} could not start on time and was missed` };
    case 'interrupted': return { kind: 'info', text: `${name} was cut short by a server restart` };
    default: return { kind: 'info', text: `${name} ended${detail}` };
  }
};

/** How a run was started: "Run now" for a manual run, else "On schedule". */
export const triggerText = (run) => (run?.trigger === 'manual' ? 'Run now' : 'On schedule');

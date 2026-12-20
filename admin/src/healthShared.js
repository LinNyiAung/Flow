// Pure helpers for the Server health page and the Email sending card: sizes, uptime, tones and the "Things that need a
// look" rows. Tones are 'fine' | 'watch' | 'problem', or null when the server can't tell.
const NO_VALUE = '\u2014';
const KB = 1024;
const MB = KB * 1024;
const GB = MB * 1024;

const trimmed = (n) => String(Number(n.toFixed(1)));

/** "2.1 GB", "38 MB", "512 KB". */
export const bytesText = (n) => {
  if (typeof n !== 'number' || !Number.isFinite(n) || n < 0) return NO_VALUE;
  if (n >= GB) return `${trimmed(n / GB)} GB`;
  if (n >= MB) return `${Math.round(n / MB)} MB`;
  return `${Math.round(n / KB)} KB`;
};

/** "Up 12 days", "Up 3 h", "Up 5 min". */
export const uptimeText = (seconds) => {
  if (typeof seconds !== 'number' || !Number.isFinite(seconds) || seconds < 0) return NO_VALUE;
  const days = Math.floor(seconds / 86400);
  if (days >= 1) return days === 1 ? 'Up 1 day' : `Up ${days} days`;
  const hours = Math.floor(seconds / 3600);
  if (hours >= 1) return `Up ${hours} h`;
  return `Up ${Math.floor(seconds / 60)} min`;
};

/** Disk by the share used (0-100): watch from 80, problem from 90. */
export const diskTone = (pct) => {
  if (typeof pct !== 'number' || !Number.isFinite(pct)) return null;
  return pct >= 90 ? 'problem' : pct >= 80 ? 'watch' : 'fine';
};

/** Memory by the share still available: watch under 15%, problem under 5%. Null when the server can't say. */
export const memoryTone = (available, total) => {
  if (typeof available !== 'number' || typeof total !== 'number' || !total) return null;
  const share = available / total;
  return share < 0.05 ? 'problem' : share < 0.15 ? 'watch' : 'fine';
};

/** The database card: a version mismatch is a problem, a slow answer (1 s or more) is a watch. */
export const databaseTone = (db) => {
  if (!db || db.error) return null;
  // A version that can't be read (no head in the code, or none in the database) is unknown, not a problem.
  if (db.migration_ok === false) return db.migration_code && db.migration_db ? 'problem' : null;
  if (typeof db.ping_ms === 'number' && db.ping_ms >= 1000) return 'watch';
  return 'fine';
};

/** "Fine" | "Watch" | "Problem"; "Not known" when the server can't tell. */
export const toneLabel = (tone) => (tone === 'fine' ? 'Fine' : tone === 'watch' ? 'Watch' : tone === 'problem' ? 'Problem' : 'Not known');

/** The Badge tone for a health tone. */
export const toneBadge = (tone) => (tone === 'fine' ? 'jade' : tone === 'watch' ? 'gold' : tone === 'problem' ? 'red' : 'grey');

/** "Up to date", or what is behind. */
export const migrationText = (db) => {
  if (db?.migration_ok) return 'Up to date';
  if (!db?.migration_code || !db?.migration_db) return 'Not known';
  return `Behind: the code expects ${db.migration_code}, the database is at ${db.migration_db}`;
};

/** "smtp.gmail.com:587 (middle dot) STARTTLS", or SSL at the end. */
export const mailServerText = (m) => `${m?.host ?? NO_VALUE}:${m?.port ?? NO_VALUE} \u00b7 ${String(m?.security || '').toUpperCase()}`;

/** "214 sent, 0 failed since the server started". */
export const mailCountsText = (stats) => `${stats?.sent ?? 0} sent, ${stats?.failed ?? 0} failed since the server started`;

/** True when every mail setting comes from today's Gmail fallback (nothing set on the server). */
export const usingGmailValues = (mail) => {
  const fb = mail?.using_fallback;
  return !!fb && typeof fb === 'object' && Object.values(fb).length > 0 && Object.values(fb).every((v) => v === true);
};

/** "Set on the server" / "Not set". */
export const passwordText = (mail) => (mail?.password_set ? 'Set on the server' : 'Not set');

const plural = (n, one, many) => `${n} ${n === 1 ? one : many}`;

/**
 * The Background jobs row. Red ("problem") only for a job failing by the alert rule's own test
 * (`scheduler.jobs_failing`: its last runs all went wrong, as many as it takes to send an alert); runs that went wrong
 * in 24 h with no job failing now are only counted ("fine"). When the scheduler part could not be read, a failed run
 * is a "watch".
 */
const jobsRow = (failed, scheduler) => {
  const failing = scheduler && !scheduler.error && typeof scheduler.jobs_failing === 'number' ? scheduler.jobs_failing : null;
  const runs = failed ? `${plural(failed, 'run', 'runs')} failed in 24 h` : 'Nothing failed in 24 h';
  const row = { key: 'jobs', label: 'Background jobs', tab: 'jobs' };
  if (failing > 0) return { ...row, text: `${plural(failing, 'job is', 'jobs are')} failing now \u00b7 ${runs}`, tone: 'problem' };
  if (failing === 0) return { ...row, text: failed ? `${runs}, none failing now` : runs, tone: 'fine' };
  return { ...row, text: runs, tone: failed ? 'watch' : 'fine' };
};

/**
 * The "Things that need a look" rows from a health answer: [{ key, label, text, tone, tab }]. `tone` is
 * 'fine' | 'watch' | 'problem'; `tab` is the page that explains it (null where there is none). A part the server could
 * not read (an `error` word) gives a row saying so, not a made-up number.
 */
export const thingsRows = (health) => {
  const things = health?.things;
  const rows = [];
  if (!things || things.error) {
    rows.push({ key: 'things', label: 'Background jobs, broadcasts and reports', text: 'Could not be read right now', tone: null, tab: null });
  } else {
    rows.push(jobsRow(things.jobs_failed_24h || 0, health?.scheduler));
    const missed = things.broadcasts_missed_24h || 0;
    const failed = things.broadcasts_failed_24h || 0;
    rows.push({
      key: 'broadcasts', label: 'Scheduled broadcasts', tab: 'broadcast',
      text: missed || failed ? `${missed} missed, ${failed} failed in 24 h` : 'None missed or failed in 24 h',
      tone: failed ? 'problem' : missed ? 'watch' : 'fine',
    });
    const stuck = things.reports_stuck || 0;
    rows.push({
      key: 'reports', label: 'Custom reports', tab: null,
      text: stuck ? `${plural(stuck, 'report', 'reports')} waiting over 20 minutes` : 'None stuck', tone: stuck ? 'watch' : 'fine',
    });
  }
  const email = health?.email;
  if (!email || email.error) {
    rows.push({ key: 'email', label: 'Emails', text: 'Could not be read right now', tone: null, tab: null });
  } else {
    const stats = email.stats || {};
    const failedMail = stats.failed || 0;
    rows.push({
      key: 'email', label: 'Emails', tab: null,
      text: `${stats.sent || 0} sent, ${failedMail} failed since the server started`, tone: failedMail && stats.last_error ? 'watch' : 'fine',
    });
  }
  const ai = health?.ai;
  if (!ai || ai.error) {
    rows.push({ key: 'ai', label: 'AI providers', text: 'Could not be read right now', tone: null, tab: 'ai' });
  } else {
    const providers = Array.isArray(ai.providers) ? ai.providers : [];
    const bad = providers.filter((p) => p.configured && (p.state === 'cooling' || p.state === 'failing'));
    rows.push({
      key: 'ai', label: 'AI providers', tab: 'ai',
      text: bad.length ? `${bad.map((p) => p.label).join(', ')}: in trouble right now` : 'All working or unused',
      tone: bad.length ? 'watch' : 'fine',
    });
    const hits = ai.cost_cap_hits_today || 0;
    rows.push({
      key: 'cap', label: 'AI cost cap', tab: null,
      text: hits ? `${plural(hits, 'person', 'people')} stopped by their cost cap today` : 'Nobody stopped today', tone: hits ? 'watch' : 'fine',
    });
  }
  return rows;
};

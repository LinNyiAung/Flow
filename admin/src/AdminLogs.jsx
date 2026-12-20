import { useState, useEffect, useRef } from 'react';
import { Activity, ChevronLeft, ChevronRight, Search } from 'lucide-react';
import { getAdminLogs, getAdminLogFilters, errorMessage } from './api';
import { fmtClockSeconds, fmtTime } from './yangonTime';
import { LOG_KINDS, actionName, actionTone, actorText, emptyLogText, groupByDay, isSystemActor, logQuery } from './activityShared';
import { emailInitials } from './people';
import { Badge, Button, Card, EmptyState, ErrorState, PageHeader, ReloadButton, Segmented, SelectField, Skeleton, cx, inputClass } from './kit';

const PAGE_SIZE = 50;

/** Newer / Page n / Older. */
function Pager({ page, setPage, loading, rows }) {
  return (
    <div className="flex items-center gap-2">
      <Button size="sm" icon={ChevronLeft} onClick={() => setPage((p) => Math.max(0, p - 1))} disabled={page === 0 || loading}>Newer</Button>
      <span className="text-xs text-muted whitespace-nowrap">Page {page + 1}</span>
      <Button size="sm" onClick={() => setPage((p) => p + 1)} disabled={loading || rows.length < PAGE_SIZE}>
        Older <ChevronRight size={16} aria-hidden="true" />
      </Button>
    </div>
  );
}

/**
 * The audit trail of admin actions (super admin only; the parent mounts it only for them). Owns its filters
 * (action, admin, a person's email), its paging (50 a page, newest first) and its loading.
 */
const AdminLogs = ({ token }) => {
  const [filters, setFilters] = useState({ actions: [], admin_emails: [] });
  const [filtersError, setFiltersError] = useState(false);
  const [filtersKey, setFiltersKey] = useState(0);
  const [action, setAction] = useState('');
  const [adminEmail, setAdminEmail] = useState('');
  const [emailInput, setEmailInput] = useState('');
  const [userEmail, setUserEmail] = useState(''); // the debounced search
  const appliedEmail = useRef('');
  const [page, setPage] = useState(0);
  const [reloadKey, setReloadKey] = useState(0);
  const [data, setData] = useState({ key: null, rows: [], error: null });

  const [kind, setKind] = useState(''); // the tab: '' (everything), changes, sign_ins or downloads
  const queryKey = `${kind}|${action}|${adminEmail}|${userEmail}|${page}|${reloadKey}`;
  const loading = data.key !== queryKey;

  useEffect(() => {
    let cancelled = false;
    getAdminLogFilters(token)
      .then((f) => {
        if (cancelled) return;
        setFilters({ actions: f?.actions || [], admin_emails: f?.admin_emails || [] });
        setFiltersError(false);
      })
      .catch((err) => {
        if (cancelled) return;
        console.error(err);
        setFiltersError(true); // the selects stay empty; the panel above them offers Retry
      });
    return () => { cancelled = true; };
  }, [token, filtersKey]);

  // The search box applies half a second after typing stops; a new search starts at the first page.
  useEffect(() => {
    const next = emailInput.trim();
    if (next === appliedEmail.current) return undefined;
    const t = setTimeout(() => {
      appliedEmail.current = next;
      setUserEmail(next);
      setPage(0);
    }, 500);
    return () => clearTimeout(t);
  }, [emailInput]);

  useEffect(() => {
    let cancelled = false;
    getAdminLogs(token, logQuery({ page, pageSize: PAGE_SIZE, action, adminEmail, userEmail, kind }))
      .then((rows) => { if (!cancelled) setData({ key: queryKey, rows: Array.isArray(rows) ? rows : [], error: null }); })
      .catch((err) => {
        if (cancelled) return;
        console.error(err);
        setData({ key: queryKey, rows: [], error: errorMessage(err, 'Failed to load the activity logs') });
      });
    return () => { cancelled = true; };
  }, [token, action, adminEmail, userEmail, kind, page, queryKey]);

  const changeFilter = (setter) => (e) => { setter(e.target.value); setPage(0); };
  const changeKind = (next) => { setKind(next); setPage(0); };
  const rows = data.rows;
  const filtered = !!(action || adminEmail || userEmail);
  const groups = groupByDay(rows);

  return (
    <div className="animate-slideIn flex flex-col gap-6">
      <PageHeader
        group="Owner"
        title="Activity log"
        description="Every change an admin makes, newest first. Times are in Yangon time."
        actions={<ReloadButton onClick={() => setReloadKey((k) => k + 1)} loading={loading} />}
      />

      {filtersError && <ErrorState title="Couldn't load the filter choices." onRetry={() => setFiltersKey((k) => k + 1)} />}

      <Card padded={false}>
        <div className="px-4 pt-4">
          <Segmented label="Kind of activity" options={LOG_KINDS} value={kind} onChange={changeKind} />
        </div>
        <div className="p-4 flex flex-wrap items-end gap-2.5 border-b border-line">
          <SelectField label="Action" value={action} onChange={changeFilter(setAction)} className="flex-1 basis-[160px]">
            <option value="">All actions</option>
            {filters.actions.map((a) => <option key={a} value={a}>{actionName(a)}</option>)}
          </SelectField>
          <SelectField label="Admin" value={adminEmail} onChange={changeFilter(setAdminEmail)} className="flex-1 basis-[160px]">
            <option value="">All admins</option>
            {filters.admin_emails.map((a) => <option key={a} value={a}>{actorText({ admin_email: a })}</option>)}
          </SelectField>
          <div className="relative flex-[2] basis-[220px] min-w-0">
            <Search size={17} aria-hidden="true" className="absolute left-3 top-1/2 -translate-y-1/2 text-muted pointer-events-none" />
            <input type="search" value={emailInput} onChange={(e) => setEmailInput(e.target.value)} maxLength={200}
              aria-label="Person's email" placeholder="Search a person's email"
              className={cx(inputClass, '!rounded-full !pl-[38px]')} />
          </div>
          <div className="ml-auto"><Pager page={page} setPage={setPage} loading={loading} rows={rows} /></div>
        </div>

        {loading ? (
          <div aria-busy="true" aria-label="Loading activity" className="flex flex-col">
            {Array.from({ length: 6 }, (_, i) => (
              <div key={i} className="flex items-center gap-3 px-5 py-4 border-b border-line-soft last:border-b-0">
                <Skeleton className="w-8 h-8 !rounded-full flex-shrink-0" />
                <div className="flex-1 min-w-0 flex flex-col gap-1.5">
                  <Skeleton className="h-3 w-2/5 max-w-[220px]" />
                  <Skeleton className="h-3 w-3/5 max-w-[320px]" />
                </div>
              </div>
            ))}
          </div>
        ) : data.error ? (
          <div className="p-4"><ErrorState title={data.error} /></div>
        ) : rows.length === 0 ? (
          <div className="p-4"><EmptyState icon={Activity} title={emptyLogText(kind, filtered)} /></div>
        ) : (
          <div className="px-5 pb-2">
            {groups.map((g) => (
              <section key={g.key} aria-label={g.heading}>
                <h3 className="m-0 pt-[18px] pb-1 text-xs font-extrabold tracking-[0.06em] uppercase text-jade">{g.heading}</h3>
                <ul className="list-none m-0 p-0">
                  {g.rows.map((log) => (
                    <li key={log.id} className="grid grid-cols-[32px_minmax(0,1fr)] sm:grid-cols-[76px_32px_minmax(0,1fr)] gap-x-3 py-3.5 border-b border-line-soft last:border-b-0 items-start">
                      <span title={fmtClockSeconds(log.timestamp)} className="hidden sm:block pt-1.5 text-[13px] font-semibold text-muted tabular-nums">{fmtTime(log.timestamp)}</span>
                      <span aria-hidden="true" className="w-8 h-8 rounded-full bg-line-soft text-body inline-flex items-center justify-center text-[11px] font-extrabold">
                        {emailInitials(log.admin_email)}
                      </span>
                      <div className="min-w-0">
                        <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
                          <b className="text-sm text-ink break-all">{actorText(log)}</b>
                          <Badge tone={actionTone(log.action)}>{actionName(log.action)}</Badge>
                          {!log.admin_id && !isSystemActor(log) && <Badge tone="gold">not an admin</Badge>}
                          <span title={fmtClockSeconds(log.timestamp)} className="sm:hidden text-xs font-semibold text-muted tabular-nums">{fmtTime(log.timestamp)}</span>
                        </div>
                        {log.target_user_email && <div className="mt-1 text-sm text-body break-all">on {log.target_user_email}</div>}
                        {log.details && <div className="mt-1 text-[13px] leading-normal text-muted break-words">{log.details}</div>}
                      </div>
                    </li>
                  ))}
                </ul>
              </section>
            ))}
          </div>
        )}

        <div className="flex items-center justify-end gap-3 p-3.5 border-t border-line">
          <Pager page={page} setPage={setPage} loading={loading} rows={rows} />
        </div>
      </Card>
    </div>
  );
};

export default AdminLogs;

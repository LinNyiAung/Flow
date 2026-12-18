import { useState, useEffect, useRef } from 'react';
import { Activity, RefreshCw, ChevronLeft, ChevronRight, Search } from 'lucide-react';
import { getAdminLogs, getAdminLogFilters, errorMessage } from './api';
import { Badge, Button, Card, EmptyState, ErrorState, IconButton, PageHeader, SelectField, Skeleton, cx, inputClass } from './kit';

const PAGE_SIZE = 50;

const fmtWhen = (iso) => (iso ? new Date(iso).toLocaleString([], { dateStyle: 'medium', timeStyle: 'medium' }) : '');
const actionLabel = (a) => String(a || '').replace(/_/g, ' ').replace(/\b\w/g, (l) => l.toUpperCase());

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

  const queryKey = `${action}|${adminEmail}|${userEmail}|${page}|${reloadKey}`;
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
    getAdminLogs(token, {
      skip: page * PAGE_SIZE, limit: PAGE_SIZE,
      action, admin_email: adminEmail, user_email: userEmail,
    })
      .then((rows) => { if (!cancelled) setData({ key: queryKey, rows: Array.isArray(rows) ? rows : [], error: null }); })
      .catch((err) => {
        if (cancelled) return;
        console.error(err);
        setData({ key: queryKey, rows: [], error: errorMessage(err, 'Failed to load the activity logs') });
      });
    return () => { cancelled = true; };
  }, [token, action, adminEmail, userEmail, page, queryKey]);

  const changeFilter = (setter) => (e) => { setter(e.target.value); setPage(0); };
  const rows = data.rows;
  const filtered = !!(action || adminEmail || userEmail);

  return (
    <div className="animate-slideIn flex flex-col gap-6">
      <PageHeader
        group="Owner"
        title="Activity Logs"
        description="Audit trail of all admin actions, newest first. Times are in your local time."
      />

      {filtersError && <ErrorState title="Couldn't load the filter choices." onRetry={() => setFiltersKey((k) => k + 1)} />}

      <Card padded={false}>
        <div className="p-4 flex flex-wrap items-end gap-2.5 border-b border-line">
          <SelectField label="Action" value={action} onChange={changeFilter(setAction)} className="flex-1 basis-[160px]">
            <option value="">All actions</option>
            {filters.actions.map((a) => <option key={a} value={a}>{actionLabel(a)}</option>)}
          </SelectField>
          <SelectField label="Admin" value={adminEmail} onChange={changeFilter(setAdminEmail)} className="flex-1 basis-[160px]">
            <option value="">All admins</option>
            {filters.admin_emails.map((a) => <option key={a} value={a}>{a}</option>)}
          </SelectField>
          <div className="relative flex-[2] basis-[220px] min-w-0">
            <Search size={17} aria-hidden="true" className="absolute left-3 top-1/2 -translate-y-1/2 text-muted pointer-events-none" />
            <input type="search" value={emailInput} onChange={(e) => setEmailInput(e.target.value)} maxLength={200}
              aria-label="Person's email" placeholder="Search a person's email"
              className={cx(inputClass, '!rounded-full !pl-[38px]')} />
          </div>
          <IconButton label="Reload" icon={RefreshCw} onClick={() => setReloadKey((k) => k + 1)} className={loading ? '[&>svg]:animate-spin' : ''} />
        </div>

        {loading ? (
          <div aria-busy="true" aria-label="Loading activity" className="flex flex-col">
            {Array.from({ length: 6 }, (_, i) => (
              <div key={i} className="flex items-center gap-3 px-5 py-4 border-b border-line-soft last:border-b-0">
                <Skeleton className="w-9 h-9 !rounded-full flex-shrink-0" />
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
          <div className="p-4"><EmptyState icon={Activity} title={filtered ? 'No activity matches these filters' : 'No activity logs found'} /></div>
        ) : (
          <ul className="list-none m-0 p-0">
            {rows.map((log) => (
              <li key={log.id} className="px-5 py-4 border-b border-line-soft last:border-b-0 flex flex-col gap-2 min-w-0">
                <div className="flex flex-col md:flex-row md:justify-between md:items-start gap-2">
                  <div className="flex items-start gap-3 min-w-0">
                    <span aria-hidden="true" className="w-9 h-9 flex-shrink-0 rounded-full bg-jade-container text-jade inline-flex items-center justify-center">
                      <Activity size={17} />
                    </span>
                    <div className="min-w-0 flex flex-col gap-0.5">
                      <div className="text-[15px] font-bold text-ink break-words">{actionLabel(log.action)}</div>
                      <div className="text-[13px] text-muted break-all">
                        by {log.admin_email}
                        {!log.admin_id && <Badge tone="gold" className="ml-2">not an admin</Badge>}
                      </div>
                      {log.target_user_email && <div className="text-[13px] text-body break-all">on {log.target_user_email}</div>}
                    </div>
                  </div>
                  <div className="text-[13px] text-muted pl-12 md:pl-0 flex-shrink-0">{fmtWhen(log.timestamp)}</div>
                </div>
                {log.details && <div className="p-3 bg-page border border-line-soft rounded-lg text-[13px] text-body font-mono ml-0 md:ml-12 break-words">{log.details}</div>}
              </li>
            ))}
          </ul>
        )}

        <div className="flex items-center justify-between gap-3 p-3.5 border-t border-line">
          <Button size="sm" icon={ChevronLeft} onClick={() => setPage((p) => Math.max(0, p - 1))} disabled={page === 0 || loading}>Newer</Button>
          <span className="text-xs text-muted">Page {page + 1}</span>
          <Button size="sm" onClick={() => setPage((p) => p + 1)} disabled={loading || rows.length < PAGE_SIZE}>
            Older <ChevronRight size={16} aria-hidden="true" />
          </Button>
        </div>
      </Card>
    </div>
  );
};

export default AdminLogs;

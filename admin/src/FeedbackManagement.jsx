import { useState, useEffect, useRef } from 'react';
import {
  MessageSquare, Star, Trash2, Bug, Lightbulb, ThumbsUp, ChevronDown,
} from 'lucide-react';
import { apiRequest, errorMessage, canWrite, isSuperAdmin } from './api';
import { useConfirm, useNotify } from './ui';
import {
  Badge, Button, Card, DataTable, EmptyState, ErrorState, IconButton, PageHeader, ReloadButton, Segmented, Skeleton, StatCard, cx, labelClass, selectClass,
} from './kit';
import { fmtWhen } from './yangonTime';
import { fmtCount } from './numbers';
import { categoryLabel, fmtAverage } from './feedbackShared';

const PAGE_SIZE = 25;
const NOT_ANSWERED = "The server didn't answer. Nothing was changed.";

const CATEGORY_OPTIONS = [
  { value: '', label: 'All' },
  { value: 'bug', label: 'Bugs' },
  { value: 'feature_request', label: 'Ideas' },
  { value: 'usability', label: 'Usability' },
  { value: 'general', label: 'General' },
];

const STATUS_TONE = { resolved: 'jade', reviewed: 'blue' }; // anything else (pending) is gold
const STATUS_PILL = {
  resolved: 'bg-jade-container text-jade',
  reviewed: 'bg-blue-container text-blue',
  pending: 'bg-gold-container text-gold',
};

function Stars({ rating, size = 14, label }) {
  if (!rating) return <span className="text-sm text-muted">No rating</span>;
  return (
    <span role="img" aria-label={label ?? `${rating} of 5 stars`} className="inline-flex gap-0.5">
      {[...Array(5)].map((_, i) => (
        <Star key={i} size={size} aria-hidden="true" className={i < rating ? 'fill-gold text-gold' : 'text-outline'} />
      ))}
    </span>
  );
}

function CategoryIcon({ category }) {
  switch (category) {
    case 'bug': return <Bug size={16} aria-hidden="true" className="text-red flex-shrink-0" />;
    case 'feature_request': return <Lightbulb size={16} aria-hidden="true" className="text-gold flex-shrink-0" />;
    case 'usability': return <ThumbsUp size={16} aria-hidden="true" className="text-blue flex-shrink-0" />;
    default: return <MessageSquare size={16} aria-hidden="true" className="text-muted flex-shrink-0" />;
  }
}

// The status of one message: a changeable pill for admins, a plain badge for moderators.
function StatusControl({ item, writable, onChange }) {
  if (!writable) {
    return <Badge tone={STATUS_TONE[item.status] ?? 'gold'} className="capitalize">{item.status}</Badge>;
  }
  return (
    <span className="relative inline-block">
      <select
        value={item.status}
        onChange={(e) => onChange(item.id, e.target.value)}
        aria-label={`Status of the feedback from ${item.user_name || item.user_email || 'Unknown'}`}
        className={cx(
          'appearance-none h-[26px] pl-3 pr-7 rounded-full border-0 text-xs font-bold cursor-pointer',
          'focus-visible:outline focus-visible:outline-2 focus-visible:outline-jade',
          STATUS_PILL[item.status] ?? STATUS_PILL.pending,
        )}
      >
        <option value="pending">Pending</option>
        <option value="reviewed">Reviewed</option>
        <option value="resolved">Resolved</option>
      </select>
      <ChevronDown size={13} aria-hidden="true" className="pointer-events-none absolute right-2 top-1/2 -translate-y-1/2" />
    </span>
  );
}

function DeleteButton({ item, onDelete }) {
  return (
    <IconButton
      label="Delete Feedback"
      icon={Trash2}
      size="sm"
      onClick={() => onDelete(item)}
      className="!text-red"
    />
  );
}

function FeedbackSkeleton() {
  return (
    <div aria-busy="true" aria-label="Loading feedback" className="flex flex-col">
      {Array.from({ length: 6 }, (_, i) => (
        <div key={i} className="flex items-center gap-3 px-4 py-3.5 border-b border-line-soft last:border-b-0">
          <div className="flex flex-col gap-1.5 w-2/5 md:w-1/5">
            <Skeleton className="h-3 w-3/4" />
            <Skeleton className="h-3 w-1/2" />
          </div>
          <Skeleton className="h-3 flex-1" />
          <Skeleton className="h-[22px] w-16 hidden md:block" />
        </div>
      ))}
    </div>
  );
}

/** onChanged(): a status or a delete changed the waiting count, so the sidebar badge should be read again. */
const FeedbackManagement = ({ token, adminRole, onChanged }) => {
  const [categoryFilter, setCategoryFilter] = useState('');
  const [statusFilter, setStatusFilter] = useState('');
  const [refreshKey, setRefreshKey] = useState(0);
  const [list, setList] = useState({ key: null, items: [], hasMore: false, error: null });
  const [loadingMore, setLoadingMore] = useState(false);
  const [stats, setStats] = useState({ data: null, error: null });
  const [statsBusy, setStatsBusy] = useState(false);
  const statsReq = useRef(0);   // the latest totals request; an older answer is dropped

  const notify = useNotify();
  const askConfirm = useConfirm();
  const writable = canWrite(adminRole);
  const canDelete = isSuperAdmin(adminRole);

  const queryKey = `${categoryFilter}|${statusFilter}|${refreshKey}`;
  const loading = list.key !== queryKey;

  // Feedback list (first page) — reloads whenever filters change or on refresh.
  useEffect(() => {
    let cancelled = false;
    apiRequest('/api/admin/feedback', {
      token,
      // `status` is sent for servers that support it; we also filter client-side below.
      params: { category: categoryFilter, status: statusFilter, skip: 0, limit: PAGE_SIZE },
    })
      .then((data) => {
        if (cancelled) return;
        const items = Array.isArray(data) ? data : [];
        setList({ key: queryKey, items, hasMore: items.length === PAGE_SIZE, error: null });
      })
      .catch((err) => {
        if (cancelled) return;
        console.error(err);
        setList({ key: queryKey, items: [], hasMore: false, error: errorMessage(err, NOT_ANSWERED) });
      });
    return () => { cancelled = true; };
  }, [token, categoryFilter, statusFilter, queryKey]);

  // Summary stats over ALL feedback (not just the loaded page).
  useEffect(() => {
    let cancelled = false;
    const req = ++statsReq.current;
    apiRequest('/api/admin/feedback/stats', { token })
      .then((data) => { if (!cancelled && req === statsReq.current) { setStats({ data, error: null }); setStatsBusy(false); } })
      .catch((err) => { if (!cancelled && req === statsReq.current) { setStats({ data: null, error: errorMessage(err, NOT_ANSWERED) }); setStatsBusy(false); } });
    return () => { cancelled = true; };
  }, [token, refreshKey]);

  const refresh = () => setRefreshKey((k) => k + 1);

  // Re-read the summary after a change without reloading the list.
  const reloadStats = () => {
    const req = ++statsReq.current;
    setStatsBusy(true);
    apiRequest('/api/admin/feedback/stats', { token })
      .then((data) => { if (req === statsReq.current) setStats({ data, error: null }); })
      .catch((err) => { if (req === statsReq.current) setStats((prev) => ({ ...prev, error: errorMessage(err, NOT_ANSWERED) })); })
      .finally(() => { if (req === statsReq.current) setStatsBusy(false); });
  };

  const loadMore = async () => {
    const keyAtStart = queryKey;
    setLoadingMore(true);
    try {
      const data = await apiRequest('/api/admin/feedback', {
        token,
        params: { category: categoryFilter, status: statusFilter, skip: list.items.length, limit: PAGE_SIZE },
      });
      const items = Array.isArray(data) ? data : [];
      setList((prev) => {
        if (prev.key !== keyAtStart) return prev; // filters changed meanwhile — drop stale page
        const seen = new Set(prev.items.map((f) => f.id));
        return { ...prev, items: [...prev.items, ...items.filter((f) => !seen.has(f.id))], hasMore: items.length === PAGE_SIZE };
      });
    } catch (err) {
      notify('error', errorMessage(err, 'Failed to load more feedback'));
    } finally {
      setLoadingMore(false);
    }
  };

  const updateStatus = async (id, newStatus) => {
    try {
      await apiRequest(`/api/admin/feedback/${encodeURIComponent(id)}/status`, {
        token,
        method: 'PUT',
        params: { status_update: newStatus },
      });
      setList((prev) => ({ ...prev, items: prev.items.map((fb) => (fb.id === id ? { ...fb, status: newStatus } : fb)) }));
      reloadStats();
      if (onChanged) onChanged();
    } catch (err) {
      notify('error', errorMessage(err, 'Failed to update status'));
    }
  };

  const deleteFeedback = async (item) => {
    const text = String(item.message ?? '');
    const excerpt = text.length > 60 ? `${text.slice(0, 60)}…` : text;
    const ok = await askConfirm({
      title: 'Delete this feedback?',
      message: `From ${item.user_name || item.user_email || 'Unknown'}: "${excerpt}" This can't be undone.`,
      confirmLabel: 'Delete',
      tone: 'danger',
      errorText: 'Failed to delete feedback',
      run: () => apiRequest(`/api/admin/feedback/${encodeURIComponent(item.id)}`, { token, method: 'DELETE' }),
    });
    if (!ok) return;
    setList((prev) => ({ ...prev, items: prev.items.filter((fb) => fb.id !== item.id) }));
    reloadStats();
    if (onChanged) onChanged();
    notify('success', 'Feedback deleted.');
  };

  const feedbacks = statusFilter ? list.items.filter((f) => f.status === statusFilter) : list.items;
  const s = stats.error ? null : stats.data;
  const notLoaded = !!stats.error;   // the design keeps the cards and shows a dash with "Not loaded"
  const statValue = (v) => (s ? fmtCount(v) : '\u2013');
  const loadError = list.error || stats.error;
  const rounded = s && typeof s.average_rating === 'number' ? Math.round(s.average_rating) : 0;

  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        group="People"
        title="Feedback"
        description={'What people send from the app\u2019s Help screen. Read the newest first, then mark each one reviewed or resolved.'}
        actions={<ReloadButton onClick={() => { refresh(); if (onChanged) onChanged(); }} loading={loading || statsBusy} />}
      />

      {loadError && !loading && (
        <ErrorState title={'Couldn\u2019t load feedback'} text={loadError} onRetry={refresh} />
      )}

      {/* Totals over all feedback */}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
        <StatCard label="Waiting for review" value={statValue(s?.pending)} note={notLoaded ? 'Not loaded' : undefined} />
        <StatCard label="Resolved" value={statValue(s?.resolved)} note={notLoaded ? 'Not loaded' : undefined} />
        <StatCard label="Total feedback" value={statValue(s?.total)} note={notLoaded ? 'Not loaded' : undefined} />
        <StatCard
          label="Average rating"
          value={(
            <span className="inline-flex flex-wrap items-center gap-2">
              {fmtAverage(s?.average_rating)}
              {rounded > 0 && <Stars rating={rounded} size={18} label={`${fmtAverage(s?.average_rating)} of 5 stars`} />}
            </span>
          )}
          note={notLoaded ? 'Not loaded' : undefined}
        />
      </div>

      <Card padded={false}>
        <div className="p-4 flex flex-wrap items-center gap-x-3 gap-y-2.5 border-b border-line">
          <Segmented label="Category" options={CATEGORY_OPTIONS} value={categoryFilter} onChange={setCategoryFilter} />
          <div className="flex items-center gap-2 flex-1 basis-[200px] min-w-0 md:flex-none md:ml-auto">
            <label htmlFor="feedback-status" className={labelClass}>Status</label>
            <div className="relative flex-1 min-w-0 md:w-[200px] md:flex-none">
              <select id="feedback-status" value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)} className={cx(selectClass, 'cursor-pointer')}>
                <option value="">All statuses</option>
                <option value="pending">Waiting for review</option>
                <option value="reviewed">Reviewed</option>
                <option value="resolved">Resolved</option>
              </select>
              <ChevronDown size={16} aria-hidden="true" className="pointer-events-none absolute right-3 top-1/2 -translate-y-1/2 text-muted" />
            </div>
          </div>
        </div>

        {loading ? (
          <FeedbackSkeleton />
        ) : list.error ? (
          <div className="p-4">
            <EmptyState icon={MessageSquare} title="No feedback to show" text="Try again with Retry above." />
          </div>
        ) : feedbacks.length === 0 && !list.hasMore ? (
          <div className="p-4">
            <EmptyState icon={MessageSquare} title="No feedback found" />
          </div>
        ) : (
          <>
            {/* Wide screens: the table. */}
            <div className="hidden md:block">
              <DataTable minWidth={900} aria-label="Feedback">
                <thead>
                  <tr>
                    <th scope="col">From</th>
                    <th scope="col">Type</th>
                    <th scope="col">Message</th>
                    <th scope="col">Rating</th>
                    <th scope="col">Status</th>
                    {canDelete && <th scope="col" className="!text-right">Actions</th>}
                  </tr>
                </thead>
                <tbody>
                  {feedbacks.map((item) => (
                    <tr key={item.id} className="align-top">
                      <td>
                        <div className="font-bold text-ink break-words">{item.user_name || 'Unknown'}</div>
                        <div className="text-xs text-muted break-all">{item.user_email}</div>
                        <div className="text-xs text-muted mt-1">{fmtWhen(item.created_at)}</div>
                      </td>
                      <td>
                        <div className="flex items-center gap-2 whitespace-nowrap">
                          <CategoryIcon category={item.category} />
                          {categoryLabel(item.category)}
                        </div>
                      </td>
                      <td><div className="max-w-md whitespace-pre-wrap break-words">{item.message}</div></td>
                      <td><Stars rating={item.rating} /></td>
                      <td><StatusControl item={item} writable={writable} onChange={updateStatus} /></td>
                      {canDelete && <td className="text-right"><DeleteButton item={item} onDelete={deleteFeedback} /></td>}
                    </tr>
                  ))}
                </tbody>
              </DataTable>
            </div>

            {/* Phones: one card per message (PhoneFeedback). */}
            <ul className="md:hidden list-none m-0 p-3 flex flex-col gap-2.5">
              {feedbacks.map((item) => (
                <li key={item.id} className="flex flex-col gap-2.5 p-3.5 rounded-[14px] bg-card border border-line min-w-0">
                  <div className="flex items-start justify-between gap-2 min-w-0">
                    <div className="min-w-0">
                      <div className="font-bold text-ink break-words">{item.user_name || 'Unknown'}</div>
                      <div className="text-xs text-muted break-all">{item.user_email}</div>
                      <div className="text-xs text-muted mt-0.5">{fmtWhen(item.created_at)}</div>
                    </div>
                    {canDelete && <DeleteButton item={item} onDelete={deleteFeedback} />}
                  </div>
                  <div className="flex items-center gap-2 text-[13px] text-body">
                    <CategoryIcon category={item.category} />
                    {categoryLabel(item.category)}
                  </div>
                  <div className="text-sm text-body leading-normal whitespace-pre-wrap break-words">{item.message}</div>
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <Stars rating={item.rating} />
                    <StatusControl item={item} writable={writable} onChange={updateStatus} />
                  </div>
                </li>
              ))}
            </ul>

            {list.hasMore && (
              <div className="p-3.5 border-t border-line flex justify-center">
                <Button size="sm" busy={loadingMore} onClick={loadMore}>Load more</Button>
              </div>
            )}
          </>
        )}
      </Card>
    </div>
  );
};

export default FeedbackManagement;

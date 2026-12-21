import { lazy, Suspense, useState, useEffect, useMemo, useRef } from 'react';
import {
  MessageSquare, Star, Trash2, Bug, Lightbulb, ThumbsUp, ChevronDown, Reply, UserPlus,
} from 'lucide-react';
import {
  apiRequest, errorMessage, canWrite, isSuperAdmin, ApiError, getFeedback, getFeedbackStats, getAssignees, assignFeedback,
} from './api';
import { useConfirm, useNotify } from './ui';
import {
  ActionMenu, Badge, Button, Card, DataTable, EmptyState, ErrorState, IconButton, PageHeader, ReloadButton, Segmented, Skeleton, StatCard, cx, labelClass, selectClass,
} from './kit';
import { fmtWhen } from './yangonTime';
import { fmtCount } from './numbers';
import { STATUS_FILTERS, STATUS_OPTIONS, categoryLabel, fmtAverage, statusLabel, statusTone } from './feedbackShared';
import { AssigneeChip, PickDialog } from './AssigneeChip';
import { FeedbackReplyDialog } from './FeedbackReplyDialog';

const FeedbackBulkBar = lazy(() => import('./FeedbackBulkBar'));

const PAGE_SIZE = 25;
const MAX_BULK = 100;   // the server takes at most 100 ids in one request
const NOT_ANSWERED = "The server didn't answer. Nothing was changed.";
const checkboxClass = 'w-[18px] h-[18px] m-0 flex-shrink-0 accent-jade cursor-pointer';

const CATEGORY_OPTIONS = [
  { value: '', label: 'All' },
  { value: 'bug', label: 'Bugs' },
  { value: 'feature_request', label: 'Ideas' },
  { value: 'usability', label: 'Usability' },
  { value: 'general', label: 'General' },
];

const STATUS_PILL = {
  resolved: 'bg-jade-container text-jade',
  reviewed: 'bg-line-soft text-body',
  waiting: 'bg-blue-container text-blue',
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
    return <Badge tone={statusTone(item.status)}>{statusLabel(item.status)}</Badge>;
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
        {STATUS_OPTIONS.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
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

// "Replied 2 times, last 21 Dec 2026, 10:31": shown under a message that was answered from here.
const ReplyNote = ({ item }) => (item.reply_count > 0 ? (
  <div className="text-xs text-muted mt-1.5">
    {item.reply_count === 1 ? 'Replied once' : `Replied ${item.reply_count} times`}
    {item.last_reply_at ? `, last ${fmtWhen(item.last_reply_at)}` : ''}
  </div>
) : null);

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

/**
 * onChanged(): a status, an assignment or a delete changed the counts, so the sidebar badge should be read again.
 * adminId: the signed-in admin's id (for "Mine" and "(you)").
 */
const FeedbackManagement = ({ token, adminRole, adminId, onChanged }) => {
  const [categoryFilter, setCategoryFilter] = useState('');
  const [statusFilter, setStatusFilter] = useState('');
  const [assignedFilter, setAssignedFilter] = useState('');   // '' (everyone's) | 'me'
  const [refreshKey, setRefreshKey] = useState(0);
  const [list, setList] = useState({ key: null, items: [], hasMore: false, error: null });
  const [loadingMore, setLoadingMore] = useState(false);
  const [stats, setStats] = useState({ data: null, error: null });
  const [statsBusy, setStatsBusy] = useState(false);
  const [assignees, setAssignees] = useState([]);
  const [replying, setReplying] = useState(null);   // the feedback whose reply pop-up is open
  const [picking, setPicking] = useState(null);     // the feedback whose "Assign to..." pop-up is open
  const [pickBusy, setPickBusy] = useState(false);
  const statsReq = useRef(0);   // the latest totals request; an older answer is dropped

  const notify = useNotify();
  const askConfirm = useConfirm();
  const writable = canWrite(adminRole);
  const canDelete = isSuperAdmin(adminRole);
  const assigned = writable ? assignedFilter : '';   // a moderator has no Mine

  const queryKey = `${categoryFilter}|${statusFilter}|${assigned}|${refreshKey}`;
  const loading = list.key !== queryKey;

  // Feedback list (first page): reloads whenever the filters change or on refresh.
  useEffect(() => {
    let cancelled = false;
    getFeedback(token, { category: categoryFilter, status: statusFilter, assigned, skip: 0, limit: PAGE_SIZE })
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
  }, [token, categoryFilter, statusFilter, assigned, queryKey]);

  // Summary stats over ALL feedback (not just the loaded page).
  useEffect(() => {
    let cancelled = false;
    const req = ++statsReq.current;
    getFeedbackStats(token)
      .then((data) => { if (!cancelled && req === statsReq.current) { setStats({ data, error: null }); setStatsBusy(false); } })
      .catch((err) => { if (!cancelled && req === statsReq.current) { setStats({ data: null, error: errorMessage(err, NOT_ANSWERED) }); setStatsBusy(false); } });
    return () => { cancelled = true; };
  }, [token, refreshKey]);

  // The admins a message can be given to (write roles only; a moderator has no menu and makes no call).
  useEffect(() => {
    if (!writable) return undefined;
    let cancelled = false;
    getAssignees(token)
      .then((data) => { if (!cancelled) setAssignees(Array.isArray(data?.items) ? data.items : []); })
      .catch((err) => { if (!cancelled) console.error(err); });
    return () => { cancelled = true; };
  }, [token, writable]);

  const refresh = () => setRefreshKey((k) => k + 1);

  // Re-read the summary after a change without reloading the list.
  const reloadStats = () => {
    const req = ++statsReq.current;
    setStatsBusy(true);
    getFeedbackStats(token)
      .then((data) => { if (req === statsReq.current) setStats({ data, error: null }); })
      .catch((err) => { if (req === statsReq.current) setStats((prev) => ({ ...prev, error: errorMessage(err, NOT_ANSWERED) })); })
      .finally(() => { if (req === statsReq.current) setStatsBusy(false); });
  };

  const loadMore = async () => {
    const keyAtStart = queryKey;
    setLoadingMore(true);
    try {
      const data = await getFeedback(token, { category: categoryFilter, status: statusFilter, assigned, skip: list.items.length, limit: PAGE_SIZE });
      const items = Array.isArray(data) ? data : [];
      setList((prev) => {
        if (prev.key !== keyAtStart) return prev; // filters changed meanwhile: drop the stale page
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

  // Assigning is a label, not a lock. In Mine a message that is no longer mine leaves the list; elsewhere it is updated in place.
  const assign = async (item, adminToAssign) => {
    try {
      const row = await assignFeedback(token, item.id, adminToAssign);
      const assignedTo = row?.assigned_to ?? null;
      const who = item.user_name || item.user_email || 'Unknown';
      setList((prev) => ({
        ...prev,
        items: assigned === 'me' && assignedTo?.id !== adminId
          ? prev.items.filter((f) => f.id !== item.id)
          : prev.items.map((f) => (f.id === item.id ? { ...f, assigned_to: assignedTo } : f)),
      }));
      reloadStats();
      notify('success', assignedTo ? `Assigned ${who}'s feedback to ${assignedTo.name}.` : `Unassigned ${who}'s feedback.`);
    } catch (err) {
      if (err instanceof ApiError && err.status === 404) refresh();   // gone: show what is true now
      throw err;
    }
  };

  const pickAssignee = async (id) => {
    const item = picking;
    setPickBusy(true);
    try {
      await assign(item, id);
      setPicking(null);
    } catch (err) {
      notify('error', errorMessage(err, 'Failed to assign the feedback'));
    } finally {
      setPickBusy(false);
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

  // A reply went out: the row shows its new status and reply note at once.
  const replySent = (id, res) => {
    setList((prev) => ({
      ...prev,
      items: prev.items.map((f) => (f.id === id
        ? { ...f, status: res?.status || f.status, reply_count: (f.reply_count || 0) + 1, last_reply_at: new Date().toISOString() }
        : f)),
    }));
    reloadStats();
    if (onChanged) onChanged();
  };

  const feedbacks = statusFilter ? list.items.filter((f) => f.status === statusFilter) : list.items;

  // Ticked rows (write roles). The ticks belong to the list they were made on and only rows still on screen count.
  const listKey = `${categoryFilter}|${statusFilter}|${assigned}`;
  const [ticks, setTicks] = useState({ key: listKey, ids: [] });
  const onScreen = useMemo(() => new Set(feedbacks.map((f) => f.id)), [feedbacks]);
  const selectedIds = useMemo(
    () => (writable && ticks.key === listKey ? ticks.ids.filter((id) => onScreen.has(id)) : []),
    [writable, ticks, listKey, onScreen],
  );
  const selectedSet = useMemo(() => new Set(selectedIds), [selectedIds]);
  const names = useMemo(() => Object.fromEntries(feedbacks.map((f) => [f.id, f.user_name || f.user_email || f.id])), [feedbacks]);
  const capped = selectedIds.length >= MAX_BULK;
  const allTicked = feedbacks.length > 0 && feedbacks.every((f) => selectedSet.has(f.id));
  const headerBox = useRef(null);
  useEffect(() => {
    if (headerBox.current) headerBox.current.indeterminate = selectedIds.length > 0 && !allTicked && !capped;
  }, [selectedIds.length, allTicked, capped]);

  const setIds = (next) => setTicks({ key: listKey, ids: next });
  const tooMany = () => notify('info', `You can tick at most ${MAX_BULK} messages for one action.`);
  const toggleOne = (id) => {
    if (selectedSet.has(id)) { setIds(selectedIds.filter((x) => x !== id)); return; }
    if (capped) { tooMany(); return; }
    setIds([...selectedIds, id]);
  };
  const toggleAll = () => {
    if (allTicked || capped) { setIds([]); return; }
    const next = [...selectedIds, ...feedbacks.map((f) => f.id).filter((id) => !selectedSet.has(id))];
    if (next.length > MAX_BULK) tooMany();
    setIds(next.slice(0, MAX_BULK));
  };
  const bulkFinished = ({ done }) => {
    const gone = new Set(done);
    setIds(selectedIds.filter((id) => !gone.has(id)));
    refresh();
    if (onChanged) onChanged();
  };

  const s = stats.error ? null : stats.data;
  const notLoaded = !!stats.error;   // the design keeps the cards and shows a dash with "Not loaded"
  const statValue = (v) => (s ? fmtCount(v) : '\u2013');
  const loadError = list.error || stats.error;
  const rounded = s && typeof s.average_rating === 'number' ? Math.round(s.average_rating) : 0;
  const showActions = writable || canDelete;

  const assignedOptions = [{ value: '', label: 'All' }, { value: 'me', label: 'Mine', count: Number.isFinite(s?.mine) ? s.mine : undefined }];
  const chipFor = (item) => (writable || item.assigned_to ? (
    <AssigneeChip
      item={{ ...item, name: item.user_name }} adminId={adminId} assignees={assignees} writable={writable} noun="feedback"
      onAssign={(row, id) => assign(item, id)}
    />
  ) : <span className="text-muted">{'\u2013'}</span>);
  const menuFor = (item) => (
    <ActionMenu
      label={`More for the feedback from ${item.user_name || item.user_email || 'Unknown'}`}
      items={[
        { key: 'reply', label: 'Reply', icon: Reply, onSelect: () => setReplying(item) },
        { key: 'assign', label: 'Assign to\u2026', icon: UserPlus, onSelect: () => setPicking(item) },
      ]}
    />
  );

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
      <div className="grid grid-cols-2 lg:grid-cols-5 gap-4">
        <StatCard label="Waiting for review" value={statValue(s?.pending)} note={notLoaded ? 'Not loaded' : undefined} />
        <StatCard label="Waiting on user" value={statValue(s?.waiting)} note={notLoaded ? 'Not loaded' : undefined} />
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
          {writable && <Segmented label="Assigned" options={assignedOptions} value={assignedFilter} onChange={setAssignedFilter} />}
          <Segmented label="Category" options={CATEGORY_OPTIONS} value={categoryFilter} onChange={setCategoryFilter} />
          <div className="flex items-center gap-2 flex-1 basis-[200px] min-w-0 md:flex-none md:ml-auto">
            <label htmlFor="feedback-status" className={labelClass}>Status</label>
            <div className="relative flex-1 min-w-0 md:w-[200px] md:flex-none">
              <select id="feedback-status" value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)} className={cx(selectClass, 'cursor-pointer')}>
                {STATUS_FILTERS.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
              </select>
              <ChevronDown size={16} aria-hidden="true" className="pointer-events-none absolute right-3 top-1/2 -translate-y-1/2 text-muted" />
            </div>
          </div>
        </div>

        {writable && selectedIds.length > 0 && (
          <Suspense fallback={<div role="status" className="px-4 py-3 text-[13px] text-muted border-b border-line">Loading actions…</div>}>
            <FeedbackBulkBar
              token={token} ids={selectedIds} names={names} assignees={assignees} adminId={adminId}
              onClear={() => setIds([])} onFinished={bulkFinished}
            />
          </Suspense>
        )}

        {loading ? (
          <FeedbackSkeleton />
        ) : list.error ? (
          <div className="p-4">
            <EmptyState icon={MessageSquare} title="No feedback to show" text="Try again with Retry above." />
          </div>
        ) : feedbacks.length === 0 && !list.hasMore ? (
          <div className="p-4">
            <EmptyState icon={MessageSquare} title={assigned === 'me' ? 'Nothing is assigned to you' : 'No feedback found'} />
          </div>
        ) : (
          <>
            {/* Wide screens: the table. */}
            <div className="hidden md:block">
              <DataTable minWidth={1000} aria-label="Feedback">
                <thead>
                  <tr>
                    {writable && (
                      <th scope="col" className="!w-10 !text-center">
                        <input
                          ref={headerBox}
                          type="checkbox"
                          aria-label="Select all feedback on screen"
                          checked={allTicked || capped}
                          onChange={toggleAll}
                          className={checkboxClass}
                        />
                      </th>
                    )}
                    <th scope="col">From</th>
                    <th scope="col">Type</th>
                    <th scope="col">Message</th>
                    <th scope="col">Rating</th>
                    <th scope="col">Assigned</th>
                    <th scope="col">Status</th>
                    {showActions && <th scope="col" className="!text-right">Actions</th>}
                  </tr>
                </thead>
                <tbody>
                  {feedbacks.map((item) => (
                    <tr key={item.id} className="align-top">
                      {writable && (
                        <td className="!text-center">
                          <input
                            type="checkbox"
                            aria-label={`Select the feedback from ${item.user_name || item.user_email || 'Unknown'}`}
                            checked={selectedSet.has(item.id)}
                            onChange={() => toggleOne(item.id)}
                            className={checkboxClass}
                          />
                        </td>
                      )}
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
                      <td>
                        <div className="max-w-md whitespace-pre-wrap break-words">{item.message}</div>
                        <ReplyNote item={item} />
                      </td>
                      <td><Stars rating={item.rating} /></td>
                      <td>{chipFor(item)}</td>
                      <td><StatusControl item={item} writable={writable} onChange={updateStatus} /></td>
                      {showActions && (
                        <td className="text-right">
                          <div className="inline-flex items-center gap-1">
                            {writable && menuFor(item)}
                            {canDelete && <DeleteButton item={item} onDelete={deleteFeedback} />}
                          </div>
                        </td>
                      )}
                    </tr>
                  ))}
                </tbody>
              </DataTable>
            </div>

            {/* Phones: one card per message (PhoneFeedback). */}
            <ul className={cx('md:hidden list-none m-0 p-3 flex flex-col gap-2.5', selectedIds.length > 0 && 'pb-24')}>
              {feedbacks.map((item) => (
                <li key={item.id} className="flex flex-col gap-2.5 p-3.5 rounded-[14px] bg-card border border-line min-w-0">
                  <div className="flex items-start justify-between gap-2 min-w-0">
                    {writable && (
                      <input
                        type="checkbox"
                        aria-label={`Select the feedback from ${item.user_name || item.user_email || 'Unknown'}`}
                        checked={selectedSet.has(item.id)}
                        onChange={() => toggleOne(item.id)}
                        className={cx(checkboxClass, 'mt-1')}
                      />
                    )}
                    <div className="min-w-0 flex-1">
                      <div className="font-bold text-ink break-words">{item.user_name || 'Unknown'}</div>
                      <div className="text-xs text-muted break-all">{item.user_email}</div>
                      <div className="text-xs text-muted mt-0.5">{fmtWhen(item.created_at)}</div>
                    </div>
                    <div className="inline-flex items-center gap-1">
                      {writable && menuFor(item)}
                      {canDelete && <DeleteButton item={item} onDelete={deleteFeedback} />}
                    </div>
                  </div>
                  <div className="flex items-center gap-2 text-[13px] text-body">
                    <CategoryIcon category={item.category} />
                    {categoryLabel(item.category)}
                  </div>
                  <div>
                    <div className="text-sm text-body leading-normal whitespace-pre-wrap break-words">{item.message}</div>
                    <ReplyNote item={item} />
                  </div>
                  {(writable || item.assigned_to) && <div>{chipFor(item)}</div>}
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
            {writable && (
              <p className="m-0 px-4 py-3 border-t border-line text-[13px] leading-normal text-muted">
                Replies reach the person in the app&rsquo;s inbox and as a push. Their answer comes as new feedback or by Viber or email.
              </p>
            )}
          </>
        )}
      </Card>

      {replying && (
        <FeedbackReplyDialog
          token={token} item={replying} onClose={() => setReplying(null)}
          onSent={(res) => replySent(replying.id, res)}
        />
      )}
      {picking && (
        <PickDialog
          assignees={assignees} current={picking.assigned_to?.id ?? ''} adminId={adminId} noun="feedback"
          item={{ ...picking, name: picking.user_name }} busy={pickBusy}
          onClose={() => setPicking(null)} onPick={pickAssignee}
        />
      )}
    </div>
  );
};

export default FeedbackManagement;

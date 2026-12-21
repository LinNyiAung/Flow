import { lazy, Suspense, useEffect, useMemo, useRef, useState } from 'react';
import { ChevronDown, ChevronRight, Download, RotateCcw, Search, Users } from 'lucide-react';
import { getGroups, getTags } from './api';
import { planLabel, PLAN_TONE } from './planLabels';
import { fmtCount, fmtUsd } from './numbers';
import { fmtDay, fmtRelativeDay } from './yangonTime';
import { MAX_BULK, personInitials, tagTone } from './people';
import { useNotify } from './ui';
import { activeText, aiCostHeading, planEndedNote, plural, usersCountLine } from './usersHelpers';
import {
  Badge, Button, Card, DataTable, EmptyState, IconButton, PageHeader, ReloadButton, Segmented, Skeleton, Spinner, cx, inputClass, selectClass,
} from './kit';

// The bulk bar and the export pop-up are only needed once a write role ticks people or presses Download CSV.
const BulkBar = lazy(() => import('./BulkBar'));
const ExportDialog = lazy(() => import('./ExportDialog'));

const checkboxClass = 'w-[18px] h-[18px] m-0 flex-shrink-0 accent-jade cursor-pointer';

function BulkBarLoading() {
  return (
    <div
      role="status"
      aria-busy="true"
      aria-label="Loading bulk actions"
      className="fixed z-30 left-3 right-3 bottom-3 rounded-2xl border border-line bg-jade-container px-4 py-3 md:static md:z-auto md:rounded-none md:border-0 md:border-b"
    >
      <Skeleton className="h-8 w-48" />
    </div>
  );
}

function ExportLoading() {
  return (
    <div role="status" aria-busy="true" aria-label="Loading" className="fixed inset-0 z-[70] flex items-center justify-center bg-[rgba(16,24,21,0.45)]">
      <span className="rounded-2xl bg-card border border-line p-5 text-jade"><Spinner size={24} /></span>
    </div>
  );
}

// A person's tags as small chips (empty list renders nothing).
function TagChips({ tags }) {
  if (!tags || tags.length === 0) return null;
  return (
    <>
      {tags.map((t) => (
        <Badge key={t.id} tone={tagTone(t.tone)} className="max-w-[140px]"><span className="truncate">{t.name}</span></Badge>
      ))}
    </>
  );
}

const PLAN_OPTIONS = [
  { value: '', label: 'All plans' },
  { value: 'free', label: 'Free' },
  { value: 'plus', label: 'Plus' },
  { value: 'pro', label: 'Pro' },
];

// The plan the user has now: an expired Plus reads Free (the stored plan is only rewritten by the hourly expiry job).
const currentPlan = (user) => user.effective_plan ?? user.subscription_type ?? 'free';

function Avatar({ name, email }) {
  return (
    <span aria-hidden="true" className="flex-shrink-0 w-8 h-8 rounded-full bg-jade-container text-jade inline-flex items-center justify-center text-[11px] font-extrabold">
      {personInitials(name, email)}
    </span>
  );
}

function PlanBadge({ user }) {
  const plan = currentPlan(user);
  return <Badge tone={PLAN_TONE[plan] ?? 'blue'}>{planLabel(plan)}</Badge>;
}

function FilterSelect({ label, value, onChange, className, children }) {
  return (
    <div className={cx('relative min-w-0', className)}>
      <select value={value} onChange={onChange} aria-label={label} className={cx(selectClass, 'cursor-pointer')}>{children}</select>
      <ChevronDown size={16} aria-hidden="true" className="pointer-events-none absolute right-3 top-1/2 -translate-y-1/2 text-muted" />
    </div>
  );
}

// The loading look (UsersLoading): the table's rows as grey shapes, cards on a phone.
function UsersSkeleton() {
  return (
    <div aria-busy="true" aria-label="Loading people" className="flex flex-col">
      {Array.from({ length: 8 }, (_, i) => (
        <div key={i} className="flex items-center gap-3 px-4 py-3 border-b border-line-soft last:border-b-0">
          <Skeleton className="w-8 h-8 !rounded-full flex-shrink-0" />
          <div className="flex-1 min-w-0 flex flex-col gap-1.5">
            <Skeleton className="h-3 w-2/5 max-w-[180px]" />
            <Skeleton className="h-3 w-3/5 max-w-[240px]" />
          </div>
          <Skeleton className="h-[22px] w-12 hidden md:block" />
          <Skeleton className="h-3 w-24 hidden md:block" />
          <Skeleton className="h-3 w-16 hidden md:block" />
        </div>
      ))}
    </div>
  );
}

const linkFocus = 'focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-jade';

// The Users tab. The Dashboard owns the data and the filters (its loader keys on them); this component only draws
// them and reports changes. Filters apply at once; the search box is applied by the Dashboard after a short pause.
export default function UsersList({
  token, loading, tabError, users, hasMore, loadingMore, onLoadMore, pageSize,
  searchQuery, onSearchQuery, onSearchNow, appliedSearch,
  plan, status, tag, group, sort, onFilters, writable,
  total, filtered, onReload, onClearFilters, onOpenUser, onOpenDeleted,
}) {
  const notify = useNotify();
  const count = usersCountLine({ shown: users.length, total, filtered, sort });

  // The tag list (for the Tag filter, the export pop-up and the bulk Tag pop-up). A failure leaves only "Any tag".
  const [tags, setTags] = useState([]);
  useEffect(() => {
    let cancelled = false;
    getTags(token).then((data) => { if (!cancelled) setTags(data?.items ?? []); }).catch(() => {});
    return () => { cancelled = true; };
  }, [token]);

  // The saved groups (for the Group filter and the export pop-up). A failure leaves only "Any group".
  const [groups, setGroups] = useState([]);
  useEffect(() => {
    let cancelled = false;
    getGroups(token).then((data) => { if (!cancelled) setGroups(data?.items ?? []); }).catch(() => {});
    return () => { cancelled = true; };
  }, [token]);
  const groupNames = useMemo(() => Object.fromEntries(groups.map((g) => [g.id, g.name])), [groups]);

  // Ticked people (write roles). The ticks belong to the list they were made on: they are dropped when the search or
  // a filter changes, and only people still on screen count (a reload can drop rows).
  const listKey = `${appliedSearch}|${plan}|${status}|${tag}|${group}|${sort}`;
  const [ticks, setTicks] = useState({ key: listKey, ids: [] });
  const onScreen = useMemo(() => new Set(users.map((u) => u.id)), [users]);
  const selectedIds = useMemo(
    () => (writable && ticks.key === listKey ? ticks.ids.filter((id) => onScreen.has(id)) : []),
    [writable, ticks, listKey, onScreen],
  );
  const selectedSet = useMemo(() => new Set(selectedIds), [selectedIds]);
  const names = useMemo(() => Object.fromEntries(users.map((u) => [u.id, u.name || u.email || u.id])), [users]);
  const capped = selectedIds.length >= MAX_BULK;
  const allTicked = users.length > 0 && users.every((u) => selectedSet.has(u.id));
  const headerBox = useRef(null);
  useEffect(() => {
    if (headerBox.current) headerBox.current.indeterminate = selectedIds.length > 0 && !allTicked && !capped;
  }, [selectedIds.length, allTicked, capped]);

  const tooMany = () => notify('info', `You can tick at most ${MAX_BULK} people for one action.`);
  const setIds = (next) => setTicks({ key: listKey, ids: next });
  const toggleOne = (id) => {
    if (selectedSet.has(id)) { setIds(selectedIds.filter((x) => x !== id)); return; }
    if (capped) { tooMany(); return; }
    setIds([...selectedIds, id]);
  };
  const toggleAll = () => {
    if (allTicked || capped) { setIds([]); return; }
    const next = [...selectedIds, ...users.map((u) => u.id).filter((id) => !selectedSet.has(id))];
    if (next.length > MAX_BULK) tooMany();
    setIds(next.slice(0, MAX_BULK));
  };
  const finished = ({ done }) => {
    const gone = new Set(done);
    setIds(selectedIds.filter((id) => !gone.has(id)));
    onReload();
  };

  const [exporting, setExporting] = useState(false);
  // The chips are plan only: "All plans" never reads as on while a status filter is (then no chip is on).
  const chipValue = plan === '' && status !== '' ? null : plan;
  const suspendedOn = status === 'suspended';
  // Only the first load shows the grey rows; a reload keeps the rows on screen (dimmed) so the page keeps its height.
  const firstLoad = loading && users.length === 0;
  const costHeading = aiCostHeading();

  return (
    <div className="flex flex-col gap-6">
      <div className="hidden md:block">
        <PageHeader
          group="People"
          title="Users"
          description={`Find a person to see their plan, usage and devices${writable ? ', or to change their plan, suspend them or send them a message.' : '.'}`}
          actions={(
            <>
              {onOpenDeleted && <Button icon={RotateCcw} onClick={onOpenDeleted}>Recently deleted</Button>}
              {writable && <Button icon={Download} onClick={() => setExporting(true)}>Download CSV</Button>}
              <ReloadButton onClick={onReload} loading={loading} />
            </>
          )}
        />
      </div>
      {/* Phones have no page header here: the link to Recently deleted (super admins) sits above the list. */}
      {onOpenDeleted && (
        <div className="md:hidden">
          <Button size="sm" icon={RotateCcw} onClick={onOpenDeleted}>Recently deleted</Button>
        </div>
      )}

      <Card padded={false}>
        <div className="p-4 flex flex-col gap-3 border-b border-line">
          <div className="flex flex-wrap items-center gap-2.5">
            <div className="relative flex-1 basis-[240px] md:basis-[300px] min-w-0 md:min-w-[200px]">
              <Search size={17} aria-hidden="true" className="absolute left-3 top-1/2 -translate-y-1/2 text-muted pointer-events-none" />
              <input
                type="search"
                aria-label={writable ? 'Search by name or email' : 'Search by name or full email'}
                placeholder={writable ? 'Search by name or email' : 'Search by name or full email'}
                value={searchQuery}
                onChange={(e) => onSearchQuery(e.target.value)}
                onKeyDown={(e) => { if (e.key === 'Enter') onSearchNow(); }}
                className={cx(inputClass, '!rounded-full !pl-[38px]')}
              />
            </div>
            <Segmented label="Plan" options={PLAN_OPTIONS} value={plan} onChange={(v) => onFilters({ subscription_type: v })} className="hidden md:inline-flex" />
            {/* Phones: the four plan chips fill a row of their own (no inner scrolling); the Suspended toggle and the
                two selects follow on the next row. On wide screens the wrapper disappears (display: contents). */}
            <Segmented fill label="Plan" options={PLAN_OPTIONS} value={chipValue} onChange={(v) => onFilters({ subscription_type: v })} className="md:hidden" />
            <div className="w-full flex flex-wrap items-center gap-2 md:contents">
              <button
                type="button"
                aria-pressed={suspendedOn}
                onClick={() => onFilters({ status: suspendedOn ? '' : 'suspended' })}
                className={cx(
                  'md:hidden h-8 px-3.5 rounded-lg text-[13px] font-bold whitespace-nowrap cursor-pointer border transition-colors flex-shrink-0', linkFocus,
                  suspendedOn ? 'bg-red-container text-red border-red-line' : 'bg-transparent text-muted border-outline',
                )}
              >
                Suspended
              </button>
              <FilterSelect label="Status" value={status} onChange={(e) => onFilters({ status: e.target.value })} className="flex-1 basis-[130px] md:flex-none md:w-[170px]">
                <option value="">All accounts</option>
                <option value="active">Not suspended</option>
                <option value="suspended">Suspended</option>
              </FilterSelect>
              <FilterSelect label="Tag" value={tag} onChange={(e) => onFilters({ tag: e.target.value })} className="flex-1 basis-[130px] md:flex-none md:w-[150px]">
                <option value="">Any tag</option>
                {tags.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
              </FilterSelect>
              <FilterSelect label="Group" value={group} onChange={(e) => onFilters({ group: e.target.value })} className="flex-1 basis-[130px] md:flex-none md:w-[170px]">
                <option value="">Any group</option>
                {groups.map((g) => <option key={g.id} value={g.id}>{g.name}</option>)}
                {group && !groupNames[group] && <option value={group}>Saved group</option>}
              </FilterSelect>
              <FilterSelect label="Sort" value={sort} onChange={(e) => onFilters({ sort: e.target.value })} className="flex-1 basis-[130px] md:flex-none md:w-[190px]">
                <option value="newest">Newest joined</option>
                <option value="oldest">Oldest joined</option>
                <option value="last_active">Last active</option>
                <option value="ai_cost">AI cost this month</option>
              </FilterSelect>
            </div>
          </div>
          {!loading && (
            <>
              <div className="hidden md:flex flex-wrap items-center gap-x-2 gap-y-1 text-[13px] text-muted">
                <span>Showing <b className="text-ink">{count.shown}</b>{count.rest}</span>
                <span aria-hidden="true">·</span>
                <span>{count.sorted}</span>
                {filtered && (
                  <button type="button" onClick={onClearFilters} className={cx('ml-1 bg-transparent border-0 p-0 text-[13px] font-bold text-jade cursor-pointer hover:underline rounded', linkFocus)}>
                    Clear filters
                  </button>
                )}
              </div>
              <div className="md:hidden flex items-center gap-2 text-[13px] text-muted">
                <span>{count.short}</span>
                {filtered && (
                  <button type="button" onClick={onClearFilters} className={cx('bg-transparent border-0 p-0 text-[13px] font-bold text-jade cursor-pointer rounded', linkFocus)}>
                    Clear filters
                  </button>
                )}
                {writable && (
                  <Button variant="ghost" size="sm" icon={Download} onClick={() => setExporting(true)} className="ml-auto">Download CSV</Button>
                )}
              </div>
            </>
          )}
        </div>

        {writable && selectedIds.length > 0 && (
          <Suspense fallback={<BulkBarLoading />}>
            <BulkBar token={token} ids={selectedIds} names={names} tags={tags} onClear={() => setIds([])} onFinished={finished} />
          </Suspense>
        )}

        {firstLoad ? (
          <UsersSkeleton />
        ) : users.length === 0 ? (
          !tabError && (
            <div className="p-4">
              <EmptyState icon={Users} title="No users found" text="Try a different search or clear the filters." />
            </div>
          )
        ) : (
          <div aria-busy={loading ? 'true' : undefined} className={cx('transition-opacity', loading && 'opacity-60')}>
            {/* Wide screens: the table. */}
            <div className="hidden md:block">
              {/* Language and Joined show from the xl width up; the person's page always has them. */}
              <DataTable className="min-w-[680px] xl:min-w-[1060px]" aria-label="Users">
                <thead>
                  <tr>
                    {writable && (
                      <th scope="col" className="!w-10 !text-center">
                        <input
                          ref={headerBox}
                          type="checkbox"
                          aria-label="Select everyone on screen"
                          checked={allTicked || capped}
                          onChange={toggleAll}
                          className={checkboxClass}
                        />
                      </th>
                    )}
                    {['Person', 'Plan', 'Activity', 'Last active'].map((h) => (
                      <th key={h} scope="col">{h}</th>
                    ))}
                    <th scope="col" className="hidden xl:table-cell">Language</th>
                    <th scope="col" className="!text-right">{costHeading}</th>
                    <th scope="col" className="hidden xl:table-cell">Joined</th>
                    <th scope="col" className="!text-center"><span className="sr-only">Open</span></th>
                  </tr>
                </thead>
                <tbody>
                  {users.map((user) => {
                    const ended = planEndedNote(user, planLabel);
                    const label = user.name || user.email || 'user';
                    return (
                      <tr key={user.id}>
                        {writable && (
                          <td className="!text-center">
                            <input
                              type="checkbox"
                              aria-label={`Select ${label}`}
                              checked={selectedSet.has(user.id)}
                              onChange={() => toggleOne(user.id)}
                              className={checkboxClass}
                            />
                          </td>
                        )}
                        <td>
                          <div className="flex items-center gap-2.5 min-w-0">
                            <Avatar name={user.name} email={user.email} />
                            <div className="flex flex-col gap-px min-w-0">
                              <span className="font-bold text-ink flex items-center gap-1.5 min-w-0">
                                <button type="button" onClick={() => onOpenUser(user)} className={cx('bg-transparent border-0 p-0 font-bold text-ink text-left cursor-pointer truncate max-w-[170px] xl:max-w-[220px] hover:underline rounded', linkFocus)}>
                                  {user.name}
                                </button>
                                {user.suspended && <Badge tone="red">Suspended</Badge>}
                              </span>
                              {user.tags?.length > 0 && (
                                <span className="flex flex-wrap items-center gap-1 my-0.5"><TagChips tags={user.tags} /></span>
                              )}
                              <span className="text-xs text-muted truncate max-w-[190px] xl:max-w-[260px]">{user.email}</span>
                            </div>
                          </div>
                        </td>
                        <td>
                          <PlanBadge user={user} />
                          {ended && <div className="text-xs text-muted mt-1">{ended}</div>}
                        </td>
                        <td>
                          <div className="flex flex-col gap-0.5">
                            <span className="font-semibold text-ink">{plural(user.total_transactions, 'transaction')}</span>
                            <span className="text-xs text-muted">{plural(user.total_goals, 'goal')} · {plural(user.device_count, 'device')}</span>
                          </div>
                        </td>
                        <td className="whitespace-nowrap">{fmtRelativeDay(user.last_active)}</td>
                        <td className="hidden xl:table-cell">{user.language ? String(user.language).toUpperCase() : ''}</td>
                        <td className="text-right">{fmtUsd(user.ai_cost_month)}</td>
                        <td className="hidden xl:table-cell whitespace-nowrap">{fmtDay(user.created_at)}</td>
                        <td className="text-center">
                          <IconButton size="sm" icon={ChevronRight} label={`Open ${label}`} onClick={() => onOpenUser(user)} className="!border-transparent !bg-transparent text-muted" />
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </DataTable>
            </div>

            {/* Phones: one card per person (PhoneUsers). */}
            <ul className={cx('md:hidden list-none m-0 p-3 flex flex-col gap-2.5', selectedIds.length > 0 && 'pb-24')}>
              {users.map((user) => {
                const ended = planEndedNote(user, planLabel);
                const active = activeText(user.last_active) || 'Never active';
                return (
                  <li key={user.id} className="flex items-start gap-2.5">
                    {writable && (
                      <input
                        type="checkbox"
                        aria-label={`Select ${user.name || user.email || 'user'}`}
                        checked={selectedSet.has(user.id)}
                        onChange={() => toggleOne(user.id)}
                        className={cx(checkboxClass, 'mt-4')}
                      />
                    )}
                    <button
                      type="button"
                      onClick={() => onOpenUser(user)}
                      aria-label={`Open ${user.name || user.email || 'user'}`}
                      className="flex-1 flex flex-col gap-2.5 p-3.5 rounded-[14px] bg-card border border-line text-left cursor-pointer min-w-0 hover:bg-hover focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-jade"
                    >
                      <span className="flex items-center gap-2.5 min-w-0">
                        <Avatar name={user.name} email={user.email} />
                        <span className="flex flex-col gap-px min-w-0 flex-1">
                          <span className="font-bold text-ink truncate">{user.name}</span>
                          <span className="text-xs text-muted truncate">{user.email}</span>
                        </span>
                        <ChevronRight size={18} aria-hidden="true" className="flex-shrink-0 text-muted" />
                      </span>
                      <span className="flex flex-wrap items-center gap-x-2 gap-y-1 text-[13px] text-muted">
                        <PlanBadge user={user} />
                        {user.suspended && <Badge tone="red">Suspended</Badge>}
                        <TagChips tags={user.tags} />
                        {ended && <span className="text-xs">{ended}</span>}
                        <span className="ml-auto text-right">{active} · AI {fmtUsd(user.ai_cost_month)}</span>
                      </span>
                    </button>
                  </li>
                );
              })}
            </ul>

            {hasMore && (
              <div className="p-3.5 border-t border-line flex justify-center">
                <Button size="sm" busy={loadingMore} onClick={onLoadMore}>Load {fmtCount(pageSize)} more</Button>
              </div>
            )}
          </div>
        )}
      </Card>

      {writable && exporting && (
        <Suspense fallback={<ExportLoading />}>
          <ExportDialog
            token={token}
            filters={{ search: appliedSearch, subscription_type: plan, status, tag, group }}
            sort={sort}
            tags={tags}
            groupNames={groupNames}
            onClose={() => setExporting(false)}
          />
        </Suspense>
      )}
    </div>
  );
}

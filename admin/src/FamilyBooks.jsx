import { useCallback, useEffect, useState } from 'react';
import { ChevronRight, Search, UsersRound } from 'lucide-react';
import { getFamilyBookStats, getFamilyBooks } from './api';
import { actionErrorMessage } from './refusals';
import { PLAN_TONE, planLabel } from './planLabels';
import { averageText, membersText, mergePage } from './familyBooksShared';
import { fmtCount } from './numbers';
import { fmtRelativeDay } from './yangonTime';
import FamilyBookDetail from './FamilyBookDetail';
import {
  Badge, Button, Card, DataTable, EmptyState, ErrorState, PageHeader, ReloadButton, Segmented, Skeleton, StatCard, cx, inputClass,
} from './kit';

const PAGE_SIZE = 50;
const SEARCH_PAUSE_MS = 350;
const PLAN_OPTIONS = [
  { value: '', label: 'All' },
  { value: 'pro', label: 'Pro' },
  { value: 'plus', label: 'Plus' },
  { value: 'free', label: 'Free' },
];

function OwnerCell({ owner }) {
  if (!owner) return <span className="text-muted">No owner</span>;
  return (
    <div className="flex flex-col gap-px min-w-0">
      <span className="flex flex-wrap items-center gap-1.5 min-w-0">
        <span className="font-semibold text-ink break-words">{owner.name || 'Unnamed'}</span>
        {owner.held && <Badge tone="grey">Deleted</Badge>}
      </span>
      {owner.email && <span className="text-xs text-muted break-all">{owner.email}</span>}
    </div>
  );
}

function MembersCell({ row }) {
  return (
    <div className="flex flex-col gap-1 items-start min-w-0">
      <span>{membersText(row)}</span>
      {row.over_limit && <Badge tone="gold">Over the plan&rsquo;s limit</Badge>}
    </div>
  );
}

function PlanBadge({ plan }) {
  return <Badge tone={PLAN_TONE[plan] ?? 'blue'}>{planLabel(plan)}</Badge>;
}

/** "last entry today" reads better than "last entry Today"; other days ("16 Dec") stay as they are. */
const lowerDay = (text) => (/^(Today|Yesterday)$/.test(text) ? text.toLowerCase() : text);

function LastEntry({ at }) {
  return at ? fmtRelativeDay(at) : <span className="text-muted">&mdash;</span>;
}

/**
 * People > Family books. Every role can look at families (who owns them, which plan covers them, who is in them, what
 * members deleted as counts); nothing here changes a family. The open family (`familyId`) belongs to the page shell, so a
 * person's page can link straight to it; the list stays mounted (hidden) under the family so its filter, search and
 * loaded rows are kept.
 */
const FamilyBooks = ({ token, familyId, onOpenFamily, onCloseFamily, onOpenUser, refreshSignal = 0 }) => {
  const [refreshKey, setRefreshKey] = useState(0);
  const [plan, setPlan] = useState('');
  const [searchText, setSearchText] = useState('');
  const [search, setSearch] = useState('');
  const [stats, setStats] = useState({ key: null, value: null, error: null });
  const [list, setList] = useState({ key: null, items: null, error: null, hasMore: false });
  const [loadingMore, setLoadingMore] = useState(false);
  const [moreError, setMoreError] = useState('');

  const reload = useCallback(() => setRefreshKey((k) => k + 1), []);

  // The search box applies after a short pause (or at once on Enter).
  useEffect(() => {
    if (searchText.trim() === search) return undefined;
    const t = setTimeout(() => setSearch(searchText.trim()), SEARCH_PAUSE_MS);
    return () => clearTimeout(t);
  }, [searchText, search]);

  const statsKey = `${refreshSignal}|${refreshKey}`;
  const queryKey = `${statsKey}|${plan}|${search}`;

  useEffect(() => {
    let cancelled = false;
    getFamilyBookStats(token)
      .then((r) => { if (!cancelled) setStats({ key: statsKey, value: r, error: null }); })
      .catch((err) => {
        if (!cancelled) setStats((s) => ({ key: statsKey, value: s.value, error: actionErrorMessage(err, 'Failed to load the totals') }));
      });
    return () => { cancelled = true; };
  }, [token, statsKey]);

  useEffect(() => {
    let cancelled = false;
    getFamilyBooks(token, { plan, search, limit: PAGE_SIZE, skip: 0 })
      .then((r) => {
        if (cancelled) return;
        const items = Array.isArray(r?.items) ? r.items : [];
        setMoreError('');
        setList({ key: queryKey, items, error: null, hasMore: items.length >= PAGE_SIZE });
      })
      .catch((err) => {
        if (cancelled) return;
        // A failed reload keeps the rows already on screen.
        setList((l) => ({ key: queryKey, items: l.items, error: actionErrorMessage(err, 'Failed to load family books'), hasMore: l.hasMore }));
      });
    return () => { cancelled = true; };
  }, [token, queryKey, plan, search]);

  const loading = list.key !== queryKey;
  const items = list.items;
  const failed = list.error && !loading;

  const loadMore = async () => {
    if (loadingMore || loading || !items) return;
    const keyAtStart = list.key;
    setLoadingMore(true);
    setMoreError('');
    try {
      const r = await getFamilyBooks(token, { plan, search, limit: PAGE_SIZE, skip: items.length });
      const more = Array.isArray(r?.items) ? r.items : [];
      setList((l) => mergePage(l, keyAtStart, more, PAGE_SIZE)); // a page for an older query is dropped
    } catch (err) {
      setMoreError(actionErrorMessage(err, 'Failed to load more'));
    } finally {
      setLoadingMore(false);
    }
  };

  const statsLoading = stats.key !== statsKey;
  const sv = stats.value;
  const statValue = (v) => (sv ? fmtCount(v) : '\u2014');

  return (
    <>
      {familyId && <FamilyBookDetail key={familyId} token={token} familyId={familyId} onBack={onCloseFamily} onOpenUser={onOpenUser} refreshSignal={refreshSignal} />}
      <div className={cx('animate-slideIn flex flex-col gap-6', familyId && 'hidden')}>
        <PageHeader
          group="People"
          title="Family books"
          description="Shared books, who&rsquo;s in them and on which plan. Help with ownership, members, read-only books and &ldquo;who deleted this?&rdquo; questions."
          actions={<ReloadButton onClick={reload} loading={loading || statsLoading} />}
        />

        {stats.error && !sv && <ErrorState title={stats.error} onRetry={reload} />}
        <div className="grid gap-3 grid-cols-2 lg:grid-cols-4" aria-busy={!sv && !stats.error ? 'true' : undefined}>
          <StatCard label="Family books" value={statValue(sv?.families)} note={sv ? `${fmtCount(sv.members)} members in all` : undefined} />
          <StatCard label="Average size" value={sv ? averageText(sv.average_size) : '\u2014'} note="Members per book" />
          <StatCard label="Read-only" value={statValue(sv?.read_only)} note="Owner isn't on Plus or Pro" />
          <StatCard label="Items deleted" value={statValue(sv?.deleted_30d)} note="By members, last 30 days" />
        </div>

        <Card padded={false}>
          <div className="p-4 flex flex-wrap items-center gap-2.5 border-b border-line">
            <div className="relative flex-1 basis-[240px] md:basis-[300px] min-w-0 md:min-w-[200px]">
              <Search size={17} aria-hidden="true" className="absolute left-3 top-1/2 -translate-y-1/2 text-muted pointer-events-none" />
              <input
                type="search"
                aria-label="Family or owner name"
                placeholder="Family or owner name"
                value={searchText}
                maxLength={100}
                onChange={(e) => setSearchText(e.target.value)}
                onKeyDown={(e) => { if (e.key === 'Enter') setSearch(searchText.trim()); }}
                className={cx(inputClass, '!rounded-full !pl-[38px]')}
              />
            </div>
            <Segmented label="Plan" options={PLAN_OPTIONS} value={plan} onChange={setPlan} className="hidden md:inline-flex" />
            <Segmented fill label="Plan" options={PLAN_OPTIONS} value={plan} onChange={setPlan} className="md:hidden" />
          </div>

          {failed && <div className="p-4"><ErrorState title={list.error} onRetry={reload} /></div>}

          {!items ? (
            !failed && (
              <div aria-busy="true" aria-label="Loading family books" className="flex flex-col gap-3 p-5">
                <Skeleton className="h-4 w-1/3" />
                <Skeleton className="h-4 w-2/3" />
                <Skeleton className="h-4 w-1/2" />
              </div>
            )
          ) : items.length === 0 ? (
            <div className="p-4">
              <EmptyState
                icon={UsersRound}
                title={search || plan ? 'No family books match' : 'No family books yet'}
                text={search || plan ? 'Try a different name or clear the plan filter.' : 'A family book appears here once someone starts one in the app.'}
              />
            </div>
          ) : (
            <>
              <div className={cx('hidden md:block transition-opacity', loading && 'opacity-60')}>
                <DataTable minWidth={900} aria-label="Family books">
                  <thead>
                    <tr>
                      <th scope="col">Family book</th>
                      <th scope="col">Owner</th>
                      <th scope="col">Plan</th>
                      <th scope="col">Members</th>
                      <th scope="col">Entries</th>
                      <th scope="col">Last entry</th>
                      <th scope="col" className="!text-right"><span className="sr-only">Open</span></th>
                    </tr>
                  </thead>
                  <tbody>
                    {items.map((row) => (
                      <tr key={row.id}>
                        <td className="font-bold text-ink break-words max-w-[220px]">{row.name}</td>
                        <td className="max-w-[240px]"><OwnerCell owner={row.owner} /></td>
                        <td><PlanBadge plan={row.plan} /></td>
                        <td><MembersCell row={row} /></td>
                        <td className="tabular-nums">{fmtCount(row.entries)}</td>
                        <td className="whitespace-nowrap"><LastEntry at={row.last_entry_at} /></td>
                        <td>
                          <div className="flex justify-end">
                            <Button size="sm" icon={ChevronRight} aria-label={`Open ${row.name}`} onClick={() => onOpenFamily(row.id)}>Open</Button>
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </DataTable>
              </div>

              {/* Phones: one card per family (PhoneFamilyBooks). */}
              <ul className={cx('md:hidden list-none m-0 p-3 flex flex-col gap-2.5 transition-opacity', loading && 'opacity-60')}>
                {items.map((row) => (
                  <li key={row.id} className="flex flex-col gap-2.5 p-3.5 rounded-[14px] bg-card border border-line min-w-0">
                    <div className="flex items-start justify-between gap-2.5 min-w-0">
                      <span className="font-bold text-ink break-words min-w-0">{row.name}</span>
                      <PlanBadge plan={row.plan} />
                    </div>
                    <OwnerCell owner={row.owner} />
                    <div className="text-[13px] text-body flex flex-col gap-1 items-start">
                      <MembersCell row={row} />
                      <span className="text-muted">
                        {fmtCount(row.entries)} {row.entries === 1 ? 'entry' : 'entries'}
                        {row.last_entry_at ? ` · last entry ${lowerDay(fmtRelativeDay(row.last_entry_at))}` : ''}
                      </span>
                    </div>
                    <div>
                      <Button size="sm" icon={ChevronRight} aria-label={`Open ${row.name}`} onClick={() => onOpenFamily(row.id)}>Open</Button>
                    </div>
                  </li>
                ))}
              </ul>

              {(list.hasMore || moreError) && (
                <div className="p-4 pt-1 flex flex-col items-center gap-2 border-t border-line">
                  {moreError && <div role="alert" className="text-[13px] text-red break-words">{moreError}</div>}
                  <Button size="sm" busy={loadingMore} disabled={loading} onClick={loadMore}>Load more</Button>
                </div>
              )}
            </>
          )}
        </Card>
      </div>
    </>
  );
};

export default FamilyBooks;

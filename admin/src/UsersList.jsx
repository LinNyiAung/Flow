import { ChevronDown, ChevronRight, Eye, RefreshCw, Search, Users } from 'lucide-react';
import { planLabel, PLAN_TONE } from './planLabels';
import {
  Badge, Button, Card, DataTable, EmptyState, IconButton, PageHeader, Segmented, Skeleton, cx, inputClass, selectClass,
} from './kit';

const fmtNum = (v) => (Number(v) || 0).toLocaleString();
const fmtUsd = (v) => `$${(Number(v) || 0).toFixed(4)}`;
const fmtDate = (iso) => (iso ? new Date(iso).toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' }) : '');

const PLAN_OPTIONS = [
  { value: '', label: 'All plans' },
  { value: 'free', label: 'Free' },
  { value: 'plus', label: 'Plus' },
  { value: 'pro', label: 'Pro' },
];

const initials = (name) => {
  const parts = String(name || '').trim().split(/\s+/).filter(Boolean);
  if (parts.length === 0) return '?';
  return (parts.length === 1 ? parts[0].slice(0, 2) : parts[0][0] + parts[1][0]).toUpperCase();
};

// The plan the user has now: an expired Plus reads Free (the stored plan is only rewritten by the hourly expiry job).
const currentPlan = (user) => user.effective_plan ?? user.subscription_type ?? 'free';
const expiredNote = (user) => (user.effective_plan === 'free' && user.subscription_type !== 'free' ? `${planLabel(user.subscription_type)} expired` : '');

function Avatar({ name }) {
  return (
    <span aria-hidden="true" className="flex-shrink-0 w-8 h-8 rounded-full bg-jade-container text-jade inline-flex items-center justify-center text-[11px] font-extrabold">
      {initials(name)}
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

// The Users tab. The Dashboard owns the data, the draft inputs and the applied filters (its loader keys on them);
// this component only draws them and reports changes.
export default function UsersList({
  writable, loading, tabError, users, hasMore, loadingMore, onLoadMore,
  searchQuery, onSearchQuery, subscriptionFilter, onSubscriptionFilter,
  sortDraft, onSortDraft, statusDraft, onStatusDraft,
  onSearch, onReset, onOpenUser,
}) {
  return (
    <div className="flex flex-col gap-6">
      <div className="hidden md:block">
        <PageHeader
          group="People"
          title="Users"
          description={writable ? 'Manage user accounts and subscriptions' : 'View user accounts and subscriptions (read-only)'}
        />
      </div>

      <Card padded={false}>
        <div className="p-4 flex flex-col gap-3 border-b border-line">
          <div className="flex flex-wrap items-center gap-2.5">
            <div className="relative flex-1 basis-[240px] min-w-0">
              <Search size={17} aria-hidden="true" className="absolute left-3 top-1/2 -translate-y-1/2 text-muted pointer-events-none" />
              <input
                type="text"
                aria-label="Search by name or email"
                placeholder="Search by name or email"
                value={searchQuery}
                onChange={(e) => onSearchQuery(e.target.value)}
                onKeyDown={(e) => { if (e.key === 'Enter') onSearch(); }}
                className={cx(inputClass, '!rounded-full !pl-[38px]')}
              />
            </div>
            <Segmented label="Subscription" options={PLAN_OPTIONS} value={subscriptionFilter} onChange={onSubscriptionFilter} />
            <FilterSelect label="Suspended filter" value={statusDraft} onChange={(e) => onStatusDraft(e.target.value)} className="flex-1 basis-[150px] md:flex-none md:w-[170px]">
              <option value="">All accounts</option>
              <option value="active">Not suspended</option>
              <option value="suspended">Suspended</option>
            </FilterSelect>
            <FilterSelect label="Sort" value={sortDraft} onChange={(e) => onSortDraft(e.target.value)} className="flex-1 basis-[150px] md:flex-none md:w-[190px]">
              <option value="newest">Newest joined</option>
              <option value="oldest">Oldest joined</option>
              <option value="last_active">Last active</option>
              <option value="ai_cost">AI cost this month</option>
            </FilterSelect>
            <Button variant="primary" icon={Search} onClick={onSearch}>Search</Button>
            <IconButton label="Clear filters and reload" icon={RefreshCw} onClick={onReset} className={loading ? '[&>svg]:animate-spin' : ''} />
          </div>
          {!loading && (
            <div className="text-[13px] text-muted">
              Showing <b className="text-ink">{fmtNum(users.length)}</b> {users.length === 1 ? 'person' : 'people'}
            </div>
          )}
        </div>

        {loading ? (
          <UsersSkeleton />
        ) : users.length === 0 ? (
          !tabError && (
            <div className="p-4">
              <EmptyState icon={Users} title="No users found" text="Try a different search or clear the filters." />
            </div>
          )
        ) : (
          <>
            {/* Wide screens: the table. */}
            <div className="hidden md:block">
              <DataTable minWidth={1060} aria-label="Users">
                <thead>
                  <tr>
                    {['User', 'Subscription', 'Activity', 'Last active', 'Language', 'AI cost (this month, UTC)'].map((h) => (
                      <th key={h} scope="col" className={h.startsWith('AI cost') ? '!text-right' : undefined}>{h}</th>
                    ))}
                    <th scope="col">Joined</th>
                    <th scope="col" className="!text-center">Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {users.map((user) => (
                    <tr key={user.id}>
                      <td>
                        <div className="flex items-center gap-2.5 min-w-0">
                          <Avatar name={user.name} />
                          <div className="flex flex-col gap-px min-w-0">
                            <span className="font-bold text-ink flex items-center gap-1.5 min-w-0">
                              <span className="truncate max-w-[220px]">{user.name}</span>
                              {user.suspended && <Badge tone="red">Suspended</Badge>}
                            </span>
                            <span className="text-xs text-muted truncate max-w-[260px]">{user.email}</span>
                          </div>
                        </div>
                      </td>
                      <td>
                        <PlanBadge user={user} />
                        {expiredNote(user) && <div className="text-xs text-muted mt-1">{expiredNote(user)}</div>}
                      </td>
                      <td>
                        <div className="flex flex-col gap-0.5">
                          <span className="font-semibold text-ink">{fmtNum(user.total_transactions)} transactions</span>
                          <span className="text-xs text-muted">{fmtNum(user.total_goals)} goals · {fmtNum(user.device_count)} {user.device_count === 1 ? 'device' : 'devices'}</span>
                        </div>
                      </td>
                      <td className="whitespace-nowrap">{user.last_active ? fmtDate(user.last_active) : 'Never'}</td>
                      <td>{user.language ? String(user.language).toUpperCase() : ''}</td>
                      <td className="text-right">{fmtUsd(user.ai_cost_month)}</td>
                      <td className="whitespace-nowrap">{fmtDate(user.created_at)}</td>
                      <td className="text-center">
                        <Button size="sm" icon={Eye} onClick={() => onOpenUser(user)} aria-label={`View ${user.name || user.email || 'user'}`}>View</Button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </DataTable>
            </div>

            {/* Phones: one card per person (PhoneUsers). */}
            <ul className="md:hidden list-none m-0 p-3 flex flex-col gap-2.5">
              {users.map((user) => (
                <li key={user.id}>
                  <button
                    type="button"
                    onClick={() => onOpenUser(user)}
                    aria-label={`View ${user.name || user.email || 'user'}`}
                    className="w-full flex flex-col gap-2.5 p-3.5 rounded-[14px] bg-card border border-line text-left cursor-pointer min-w-0 hover:bg-hover focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-jade"
                  >
                    <span className="flex items-center gap-2.5 min-w-0">
                      <Avatar name={user.name} />
                      <span className="flex flex-col gap-px min-w-0 flex-1">
                        <span className="font-bold text-ink truncate">{user.name}</span>
                        <span className="text-xs text-muted truncate">{user.email}</span>
                      </span>
                      <ChevronRight size={18} aria-hidden="true" className="flex-shrink-0 text-muted" />
                    </span>
                    <span className="flex flex-wrap items-center gap-x-2 gap-y-1 text-[13px] text-muted">
                      <PlanBadge user={user} />
                      {user.suspended && <Badge tone="red">Suspended</Badge>}
                      {expiredNote(user) && <span className="text-xs">{expiredNote(user)}</span>}
                      <span className="ml-auto text-right">
                        {user.last_active ? `Active ${fmtDate(user.last_active)}` : 'Never active'} · AI {fmtUsd(user.ai_cost_month)}
                      </span>
                    </span>
                    <span className="text-xs text-muted">
                      {fmtNum(user.total_transactions)} transactions · {fmtNum(user.total_goals)} goals · {fmtNum(user.device_count)} {user.device_count === 1 ? 'device' : 'devices'}
                      {user.language ? ` · ${String(user.language).toUpperCase()}` : ''}
                      {user.created_at ? ` · Joined ${fmtDate(user.created_at)}` : ''}
                    </span>
                  </button>
                </li>
              ))}
            </ul>

            {hasMore && (
              <div className="p-3.5 border-t border-line flex justify-center">
                <Button size="sm" busy={loadingMore} onClick={onLoadMore}>Load more ({users.length} shown)</Button>
              </div>
            )}
          </>
        )}
      </Card>
    </div>
  );
}

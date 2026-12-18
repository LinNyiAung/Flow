import { ArrowUpCircle, ChevronRight, RefreshCw } from 'lucide-react';
import Trends from './Trends';
import { Card, IconButton, PageHeader, Skeleton, StatCard } from './kit';
import { fmtYangonDay, greetingFor, yangonHour } from './yangonTime';

const fmtNum = (v) => (Number(v) || 0).toLocaleString();

const GRID = 'grid grid-cols-2 gap-2.5 md:gap-4 md:grid-cols-[repeat(auto-fit,minmax(210px,1fr))]';

function OverviewSkeleton() {
  return (
    <div className={GRID} aria-busy="true" aria-label="Loading the overview">
      {Array.from({ length: 8 }, (_, i) => (
        <StatCard key={i} label={<Skeleton className="h-3 w-1/2" />} value={<Skeleton className="h-7 w-2/5" />} />
      ))}
    </div>
  );
}

// The Overview tab: what needs an answer, today's numbers and the trend charts.
// The Dashboard loads `stats` and `systemStats` and passes them in.
export default function Overview({ token, stats, systemStats, loading, adminName, onReload, onOpenRequests }) {
  const hasData = Boolean(stats && systemStats);
  const header = (
    <PageHeader
      title={hasData ? `${greetingFor(yangonHour())}, ${String(adminName).split(' ')[0]}` : 'Overview'}
      description={hasData ? `${fmtYangonDay()} · Yangon time. Here is what needs you first, then how the app is doing.` : undefined}
      actions={<IconButton label="Reload" icon={RefreshCw} onClick={onReload} />}
    />
  );

  if (!hasData) {
    return (
      <div className="flex flex-col gap-6">
        {header}
        {loading && <OverviewSkeleton />}
      </div>
    );
  }

  const pending = Number(systemStats.pending_upgrade_requests) || 0;
  const cards = [
    { label: 'Total Users', value: stats.total_users },
    { label: 'Active Today', value: systemStats.active_users_today },
    { label: 'Active (7 days)', value: stats.active_users_last_7_days },
    { label: 'New Users (30d)', value: stats.new_users_last_30_days },
    { label: 'Free Users', value: stats.free_users },
    { label: 'Plus Users', value: stats.plus_users },
    { label: 'Pro Users', value: stats.pro_users },
    { label: 'Paid Users (Plus + Pro)', value: stats.paid_users },
    { label: 'Total Transactions', value: stats.total_transactions },
    { label: 'Total Goals', value: stats.total_goals },
  ];
  const recent = [
    { label: 'New Today', value: systemStats.new_users_today },
    { label: 'New This Week', value: systemStats.new_users_this_week },
    { label: 'New This Month', value: systemStats.new_users_this_month },
    { label: 'Active This Week', value: systemStats.active_users_this_week },
  ];

  return (
    <div className="flex flex-col gap-6">
      {header}

      <div className="flex flex-col gap-2.5">
        <h2 className="m-0 text-sm font-extrabold text-ink">Needs attention</h2>
        <div className="grid grid-cols-1 md:grid-cols-[repeat(auto-fit,minmax(210px,1fr))] md:gap-4">
          <button
            type="button"
            onClick={onOpenRequests}
            className="flex items-center gap-3 md:flex-col md:items-stretch md:gap-2.5 p-3.5 md:p-4 rounded-[14px] md:rounded-2xl bg-card border border-line text-left cursor-pointer min-w-0 shadow-[0_1px_2px_rgba(16,24,21,0.05)] hover:bg-hover focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-jade"
          >
            <span className="flex items-center justify-between md:w-full flex-shrink-0">
              <span className="w-9 h-9 md:w-[34px] md:h-[34px] rounded-[10px] bg-gold-container text-gold inline-flex items-center justify-center">
                <ArrowUpCircle size={18} aria-hidden="true" />
              </span>
              <ChevronRight size={18} aria-hidden="true" className="hidden md:block text-muted" />
            </span>
            <span className="flex-1 min-w-0 flex flex-col gap-0.5">
              <span className="flex items-baseline gap-2">
                <span className="text-[26px] leading-tight font-extrabold text-ink tabular-nums">{fmtNum(pending)}</span>
                <span className="text-[15px] md:text-sm font-bold text-ink">{pending === 1 ? 'upgrade request' : 'upgrade requests'}</span>
              </span>
              <span className="text-[13px] text-muted">{pending > 0 ? 'Waiting for an answer' : 'Nothing is waiting'}</span>
            </span>
            <ChevronRight size={18} aria-hidden="true" className="md:hidden flex-shrink-0 text-muted" />
          </button>
        </div>
      </div>

      <div className={GRID}>
        {cards.map((c) => <StatCard key={c.label} label={c.label} value={fmtNum(c.value)} />)}
      </div>

      <Card title="Recent Activity">
        <div className="grid grid-cols-2 md:grid-cols-4 gap-4 md:gap-5">
          {recent.map((r) => (
            <div key={r.label} className="flex flex-col gap-1 min-w-0">
              <div className="text-[13px] font-semibold text-body">{r.label}</div>
              <div className="text-[28px] leading-tight font-extrabold tracking-[-0.5px] text-ink tabular-nums">{fmtNum(r.value)}</div>
            </div>
          ))}
        </div>
      </Card>

      <Trends token={token} />
    </div>
  );
}

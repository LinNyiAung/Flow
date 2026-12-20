import { lazy, Suspense, useState, useEffect } from 'react';
import { getAiUsageStats, isSuperAdmin } from './api';
import Trends from './Trends';
import AttentionSkeleton from './AttentionSkeleton';
import { Card, PageHeader, ReloadButton, Segmented, Skeleton } from './kit';
import {
  activeSubLine, aiCostNote, fmtPct, joinedSubLine, paidSubLine, planMix, yangonMonthStartIso,
} from './overviewHelpers';
import { fmtCount, fmtUsd } from './numbers';
import { fmtYangonDay, greetingFor, yangonHour } from './yangonTime';

// The new parts are their own chunks so the main bundle stays small.
const OverviewAttention = lazy(() => import('./OverviewAttention'));
const RecentActivityCard = lazy(() => import('./RecentActivityCard'));

const KPI_GRID = 'grid grid-cols-1 sm:grid-cols-3 gap-2.5 md:gap-4';

// A KPI card as the design draws it: label, a 30 px number and a sub-line.
function Kpi({ label, value, note }) {
  return (
    <section className="bg-card border border-line rounded-2xl shadow-card px-5 py-[18px] flex flex-col gap-1.5 min-w-0 box-border">
      <div className="text-[13px] font-semibold text-body">{label}</div>
      <div className="text-[30px] leading-tight font-extrabold tracking-[-0.6px] text-ink tabular-nums break-words">{value}</div>
      {note != null && note !== '' && <div className="text-[13px] text-muted">{note}</div>}
    </section>
  );
}

function OverviewSkeleton() {
  return (
    <div className={KPI_GRID} aria-busy="true" aria-label="Loading the overview">
      {Array.from({ length: 3 }, (_, i) => (
        <Kpi key={i} label={<Skeleton className="h-3 w-1/2" />} value={<Skeleton className="h-7 w-2/5" />} note={<Skeleton className="h-3 w-3/4" />} />
      ))}
    </div>
  );
}

function PlanMixCard({ stats, systemStats }) {
  const mix = planMix({ free: stats.free_users, plus: stats.plus_users, pro: stats.pro_users });
  const barLabel = mix.map((r) => `${r.label} ${fmtPct(r.pct)}`).join(', ');
  return (
    <Card title="Plan mix" subtitle="Plan each person has today">
      <div role="img" aria-label={barLabel} className="flex gap-0.5 h-3.5 rounded-[7px] overflow-hidden bg-track">
        {mix.map((r) => r.width > 0 && <div key={r.key} className={r.tone} style={{ width: `${r.width}%` }} />)}
      </div>
      <ul className="flex flex-col gap-2.5 min-w-0 m-0 p-0 list-none">
        {mix.map((r) => (
          <li key={r.key} className="flex items-center gap-2.5 text-sm">
            <span className={`w-2.5 h-2.5 rounded-[3px] flex-shrink-0 ${r.tone}`} aria-hidden="true" />
            <span className="flex-1 min-w-0 font-semibold text-ink">{r.label}</span>
            <span className="font-bold text-ink tabular-nums">{fmtCount(r.count)}</span>
            <span className="w-11 text-right text-muted tabular-nums">{fmtPct(r.pct)}</span>
          </li>
        ))}
      </ul>
      <div className="border-t border-line-soft pt-3.5 grid grid-cols-2 gap-3.5">
        {[{ label: 'New today', value: systemStats.new_users_today }, { label: 'New this week', value: systemStats.new_users_this_week }].map((r) => (
          <div key={r.label} className="flex flex-col gap-1 min-w-0">
            <div className="text-[13px] font-semibold text-body">{r.label}</div>
            <div className="text-[28px] leading-tight font-extrabold tracking-[-0.5px] text-ink tabular-nums">{fmtCount(r.value)}</div>
          </div>
        ))}
      </div>
    </Card>
  );
}

// The Overview tab: what needs an answer, the headline numbers and the sign-ups chart.
// The Dashboard loads `stats` and `systemStats` and passes them in.
export default function Overview({ token, stats, systemStats, loading, adminName, adminRole, onReload, onOpenRequests, onNavigate }) {
  const [range, setRange] = useState(30);        // chart window: 7, 30 or 90 days
  const [reloadKey, setReloadKey] = useState(0);   // tells the chart to fetch again when Reload is pressed
  const [aiCost, setAiCost] = useState(null);   // this month's AI cost in USD; null (card left out) if it can't be read
  const hasData = Boolean(stats && systemStats);

  useEffect(() => {
    const controller = new AbortController();
    getAiUsageStats(token, yangonMonthStartIso(), controller.signal)
      .then((res) => setAiCost(Number.isFinite(Number(res?.total_cost_usd)) && res?.total_cost_usd != null ? Number(res.total_cost_usd) : null))
      .catch((err) => { if (err?.name !== 'AbortError') setAiCost(null); });
    return () => controller.abort();
  }, [token, reloadKey]);
  const reload = () => { setReloadKey((n) => n + 1); onReload(); };
  const header = (
    <PageHeader
      title={hasData ? `${greetingFor(yangonHour())}, ${String(adminName).split(' ')[0]}` : 'Overview'}
      description={hasData ? `${fmtYangonDay()} · Yangon time. Here is what needs you first, then how the app is doing.` : undefined}
      actions={(
        <>
          <Segmented
            label="Chart period"
            value={range}
            onChange={setRange}
            options={[{ value: 7, label: '7 days' }, { value: 30, label: '30 days' }, { value: 90, label: '90 days' }]}
          />
          <ReloadButton onClick={reload} loading={loading} />
        </>
      )}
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

  // A tile opens its page; the upgrade-requests tile keeps using the old `onOpenRequests` hook where it is given.
  const openPage = (tab) => {
    if (tab === 'upgrade-requests' && onOpenRequests) onOpenRequests();
    else if (onNavigate) onNavigate(tab);
  };
  const superAdmin = isSuperAdmin(adminRole);

  return (
    <div className="flex flex-col gap-6">
      {header}

      <Suspense fallback={(
        <div className="flex flex-col gap-2.5">
          <h2 className="m-0 text-sm font-extrabold text-ink">Needs attention</h2>
          <AttentionSkeleton />
        </div>
      )}
      >
        <OverviewAttention token={token} role={adminRole} reloadKey={reloadKey} onNavigate={openPage} />
      </Suspense>

      <div className={aiCost == null ? KPI_GRID : 'grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-2.5 md:gap-4'}>
        <Kpi label="Total users" value={fmtCount(stats.total_users)} note={joinedSubLine(stats.new_users_last_30_days, 30)} />
        <Kpi
          label="Active in 7 days"
          value={fmtCount(stats.active_users_last_7_days)}
          note={activeSubLine(stats.active_users_last_7_days, stats.total_users, systemStats.active_users_today)}
        />
        <Kpi label="Paid users" value={fmtCount(stats.paid_users)} note={paidSubLine(stats.plus_users, stats.pro_users)} />
        {aiCost != null && (
          <Kpi label="AI cost this month" value={fmtUsd(aiCost)} note={aiCostNote(aiCost, stats.active_users_last_7_days)} />
        )}
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4 items-stretch">
        <div className="lg:col-span-2 min-w-0 flex flex-col [&>section]:flex-1">
          <Trends token={token} range={range} active7={stats.active_users_last_7_days} reloadKey={reloadKey} />
        </div>
        <div className={`min-w-0 flex flex-col gap-4 ${superAdmin ? '' : '[&>section]:flex-1'}`}>
          <PlanMixCard stats={stats} systemStats={systemStats} />
          {superAdmin && (
            <Suspense
              fallback={(
                <Card title="Recent admin activity" subtitle="The latest changes admins made">
                  <div aria-busy="true" aria-label="Loading recent activity" className="flex flex-col gap-3">
                    {Array.from({ length: 3 }, (_, i) => (
                      <div key={i} className="flex items-center gap-3">
                        <Skeleton className="w-8 h-8 !rounded-full flex-shrink-0" />
                        <div className="flex-1 min-w-0 flex flex-col gap-1.5">
                          <Skeleton className="h-3 w-2/5" />
                          <Skeleton className="h-3 w-3/5" />
                        </div>
                      </div>
                    ))}
                  </div>
                </Card>
              )}
            >
              <RecentActivityCard token={token} reloadKey={reloadKey} onNavigate={openPage} />
            </Suspense>
          )}
        </div>
      </div>

      <Card title="In the app">
        <div className="grid grid-cols-2 gap-5">
          {[{ label: 'Transactions', value: stats.total_transactions }, { label: 'Goals', value: stats.total_goals }].map((r) => (
            <div key={r.label} className="flex flex-col gap-1 min-w-0">
              <div className="text-[13px] font-semibold text-body">{r.label}</div>
              <div className="text-[28px] leading-tight font-extrabold tracking-[-0.5px] text-ink tabular-nums break-words">{fmtCount(r.value)}</div>
            </div>
          ))}
        </div>
      </Card>
    </div>
  );
}

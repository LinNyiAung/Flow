import { useState, useEffect, useCallback } from 'react';
import MoneyBills from './MoneyBills';
import MoneyBookkeeping from './MoneyBookkeeping';
import MoneyChart from './MoneyChart';
import MoneyPerPlan from './MoneyPerPlan';
import MoneyPayments from './MoneyPayments';
import MoneyRate from './MoneyRate';
import { getMoneySummary, fmtKs } from './api';
import { currentMonth, moneyError, shiftMonth } from './moneyFormat';
import { fmtUsd } from './numbers';
import { monthName, sumMonths } from './moneyFigures';
import { LoadError } from './MoneyParts';
import { Card, PageHeader, ReloadButton, Skeleton, cx } from './kit';

const num = (v) => Number(v) || 0;

/** Bills as they are paid: "$25.00 + 20,000 Ks", or "0 Ks" when there are none. */
const billsText = (p) => {
  const parts = [];
  if (num(p.bills_usd) > 0) parts.push(fmtUsd(p.bills_usd));
  if (num(p.bills_mmk) > 0) parts.push(fmtKs(p.bills_mmk));
  return parts.length ? parts.join(' + ') : fmtKs(0);
};

function Row({ label, children }) {
  return (
    <div className="flex items-baseline justify-between gap-3 py-[7px] border-b border-line-soft last:border-b-0 text-sm">
      <dt className="text-muted">{label}</dt>
      <dd className="m-0 font-bold text-ink text-right tabular-nums break-words min-w-0">{children}</dd>
    </div>
  );
}

/** One period: the profit, then money in, estimated, AI cost, bills and costs. `hasRate` is whether any rate is set. */
function PeriodCard({ title, period, hasRate }) {
  const profit = period.profit_mmk;
  return (
    <Card title={title} className="!gap-3">
      <div className="flex flex-col gap-0.5 min-w-0">
        <span className="text-xs font-bold text-muted">Profit</span>
        {profit === null || profit === undefined
          ? <span className="text-sm text-muted">{hasRate ? 'No profit figure for this time' : 'Set a rate to see profit'}</span>
          : <span className={cx('text-[28px] leading-tight font-extrabold tracking-[-0.5px] tabular-nums break-words', profit >= 0 ? 'text-jade' : 'text-red')}>{fmtKs(num(profit))}</span>}
      </div>
      <dl className="m-0">
        <Row label="Money in">{fmtKs(num(period.money_in_mmk))}</Row>
        <Row label="of which estimated">{fmtKs(num(period.estimated_mmk))}</Row>
        <Row label="AI cost">{fmtUsd(period.ai_cost_usd)}</Row>
        <Row label="Bills">{billsText(period)}</Row>
        {hasRate && period.costs_mmk !== null && period.costs_mmk !== undefined && <Row label="Costs in Ks">{fmtKs(num(period.costs_mmk))}</Row>}
      </dl>
    </Card>
  );
}

function MoneySkeleton() {
  return (
    <div aria-busy="true" aria-label="Loading" className="flex flex-col gap-6">
      <div className="grid grid-cols-[repeat(auto-fit,minmax(min(260px,100%),1fr))] gap-4">
        {[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-56 w-full" />)}
      </div>
      <Skeleton className="h-64 w-full" />
    </div>
  );
}

export default function Money({ token }) {
  const [summary, setSummary] = useState(null);
  const [error, setError] = useState(null);
  const [attempt, setAttempt] = useState(0);
  const [refresh, setRefresh] = useState(0);   // the header Reload: payments, bills and rates load again too
  const [busy, setBusy] = useState(true);

  useEffect(() => {
    const controller = new AbortController();
    getMoneySummary(token, controller.signal)
      .then((res) => { setSummary(res); setError(null); setBusy(false); })
      .catch((err) => {
        if (err?.name === 'AbortError') return;
        setError(moneyError(err, 'Could not load the money figures.'));
        setBusy(false);
      });
    return () => controller.abort();
  }, [token, attempt]);

  const changed = useCallback(() => setAttempt((n) => n + 1), []);
  const reload = () => { setBusy(true); setAttempt((n) => n + 1); setRefresh((n) => n + 1); };
  const retry = () => { setBusy(true); setAttempt((n) => n + 1); };
  const hasRate = !!summary?.rate;
  const superOnly = error === 'Only super admins can see money.';
  const now = currentMonth();
  const year = summary ? sumMonths(summary.months) : null;

  return (
    <section className="animate-slideIn flex flex-col gap-6" aria-label="Money">
      <PageHeader
        group="Owner"
        title="Money"
        description="What came in, what the app costs to run, and the profit, in kyat. Only super admins see this page."
        actions={<ReloadButton onClick={reload} loading={busy} />}
      />
      {error && <LoadError message={error} onRetry={superOnly ? null : retry} />}
      {!summary && busy && <MoneySkeleton />}
      {summary && (
        <>
          <div className="grid grid-cols-[repeat(auto-fit,minmax(min(260px,100%),1fr))] gap-4">
            <PeriodCard title={`${monthName(summary.this_month.month || now)} so far`} period={summary.this_month} hasRate={hasRate} />
            <PeriodCard title={monthName(summary.last_month.month || shiftMonth(now, -1))} period={summary.last_month} hasRate={hasRate} />
            <PeriodCard title="Last 12 months" period={year} hasRate={hasRate} />
            <PeriodCard title="All time" period={summary.all_time} hasRate={hasRate} />
          </div>
          <div className="flex flex-wrap items-start gap-4">
            <div className="flex-[2_1_520px] min-w-0 flex flex-col gap-4">
              <MoneyChart months={summary.months} hasRate={hasRate} />
            </div>
            <div className="flex-[1_1_300px] min-w-0 flex flex-col gap-4">
              <MoneyRate token={token} rate={summary.rate} onDone={changed} refresh={refresh} />
            </div>
          </div>
          <MoneyPerPlan token={token} refresh={refresh + attempt} />
          <div className="grid grid-cols-[repeat(auto-fit,minmax(min(400px,100%),1fr))] gap-4 items-start">
            <MoneyBills token={token} onChanged={changed} refresh={refresh} />
            <MoneyPayments token={token} estimatedRows={num(summary.estimated_rows)} onChanged={changed} refresh={refresh} />
            <MoneyBookkeeping token={token} />
          </div>
        </>
      )}
    </section>
  );
}

import { useState, useEffect, useCallback } from 'react';
import Bars from './Bars';
import MoneyBills from './MoneyBills';
import MoneyPayments from './MoneyPayments';
import { getMoneySummary, setRate, fmtKs } from './api';
import { useNotify } from './ui';
import { currentMonth, fmtUsd, monthText, moneyError } from './moneyFormat';
import { MonthSelect, LoadError } from './MoneyParts';
import { Button, Card, PageHeader, Skeleton, Spinner, TextField, cx } from './kit';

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

function PeriodCard({ title, period, hasRate }) {
  const profit = period.profit_mmk;
  return (
    <Card title={title} className="!gap-3">
      <div className="flex flex-col gap-0.5 min-w-0">
        <span className="text-xs font-bold text-muted">Profit</span>
        {profit === null || profit === undefined
          ? <span className="text-sm text-muted">Set a rate to see profit</span>
          : <span className={cx('text-[28px] leading-tight font-extrabold tracking-[-0.5px] tabular-nums break-words', profit >= 0 ? 'text-jade' : 'text-red')}>{fmtKs(num(profit))}</span>}
      </div>
      <dl className="m-0">
        <Row label="Money in">{fmtKs(num(period.money_in_mmk))}</Row>
        {num(period.estimated_mmk) !== 0 && (
          <Row label="of which estimated"><span className="text-gold">{fmtKs(num(period.estimated_mmk))}</span></Row>
        )}
        <Row label="AI cost">{fmtUsd(period.ai_cost_usd)}</Row>
        <Row label="Bills">{billsText(period)}</Row>
        {hasRate && period.costs_mmk !== null && <Row label="Costs in Ks">{fmtKs(num(period.costs_mmk))}</Row>}
      </dl>
    </Card>
  );
}

function Chart({ months, hasRate }) {
  const items = [];
  months.forEach((m) => {
    const label = monthText(m.month);
    items.push({ label: `${label} money in`, axis: label, value: num(m.money_in_mmk), tone: 'emerald' });
    if (hasRate) items.push({ label: `${label} costs`, axis: label, value: num(m.costs_mmk), tone: 'amber' });
  });
  const profit = hasRate ? months.map((m) => ({ label: monthText(m.month), value: num(m.profit_mmk), tone: num(m.profit_mmk) >= 0 ? 'emerald' : 'rose' })) : [];
  const first = months[0] && monthText(months[0].month);
  const last = months.length ? monthText(months[months.length - 1].month) : '';

  return (
    <Card title="Last 12 months">
      <p className="m-0 -mt-3 text-[13px] text-muted">{first} to {last}, in kyat</p>
      <div className="flex flex-wrap gap-x-4 gap-y-1 text-[13px] font-semibold text-body">
        <span className="flex items-center gap-1.5"><span className="w-2.5 h-2.5 rounded-[3px] bg-chart-1" aria-hidden="true" />Money in</span>
        {hasRate && <span className="flex items-center gap-1.5"><span className="w-2.5 h-2.5 rounded-[3px] bg-chart-2" aria-hidden="true" />Costs (AI and bills)</span>}
      </div>
      <Bars items={items} format={fmtKs} ariaLabel="Money in and costs per month" />
      {hasRate ? (
        <>
          <h3 className="m-0 mt-1 text-sm font-bold text-ink">Profit per month</h3>
          <Bars items={profit} format={fmtKs} ariaLabel="Profit per month" />
          <p className="m-0 text-xs text-muted">Green is a profit, red is a loss.</p>
        </>
      ) : (
        <p className="m-0 text-xs text-muted">Set a rate to see costs and profit.</p>
      )}
    </Card>
  );
}

function RateCard({ token, rate, onDone }) {
  const notify = useNotify();
  const [open, setOpen] = useState(false);
  const [text, setText] = useState('');
  const [from, setFrom] = useState(currentMonth());
  const [touched, setTouched] = useState(false);
  const [busy, setBusy] = useState(false);
  const t = text.trim();
  const value = Number(t);
  const problem = !/^\d+(\.\d{1,4})?$/.test(t) || value <= 0 || value >= 1e6 ? 'Type kyat per $1: more than 0, under 1,000,000, at most 4 decimals.' : null;

  const submit = async (e) => {
    e.preventDefault();
    setTouched(true);
    if (problem) return;
    setBusy(true);
    try {
      await setRate(token, value, from);
      notify('success', `Rate saved: ${value.toLocaleString('en-US')} Ks per $1 from ${monthText(from)}.`);
      setOpen(false);
      setText('');
      setTouched(false);
      onDone();
    } catch (err) {
      notify('error', moneyError(err, 'Could not save the rate.'));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Card title="Dollar rate" aria-label="Dollar rate">
      <p className="m-0 text-sm text-body">
        {rate ? `${Number(rate.mmk_per_usd).toLocaleString('en-US')} Ks per $1, from ${monthText(rate.from_month)}.` : 'No rate set yet.'}
      </p>
      {!open ? (
        <div><Button variant="primary" onClick={() => setOpen(true)}>Set new rate</Button></div>
      ) : (
        <form onSubmit={submit} noValidate className="grid grid-cols-1 sm:grid-cols-2 gap-3">
          <TextField label="Kyat per $1" id="rate-value" type="text" inputMode="decimal" maxLength={11} value={text}
            error={touched ? problem : null}
            onChange={(e) => setText(e.target.value.replace(/[^\d.]/g, ''))} />
          <MonthSelect label="From month" id="rate-from" value={from} onChange={setFrom} />
          <div className="sm:col-span-2 flex flex-wrap gap-2">
            <Button type="submit" variant="primary" busy={busy}>Save rate</Button>
            <Button onClick={() => setOpen(false)}>Cancel</Button>
          </div>
        </form>
      )}
    </Card>
  );
}

function MoneySkeleton() {
  return (
    <div aria-busy="true" aria-label="Loading" className="flex flex-col gap-6">
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
        {[0, 1, 2].map((i) => <Skeleton key={i} className="h-56 w-full" />)}
      </div>
      <Skeleton className="h-64 w-full" />
    </div>
  );
}

export default function Money({ token }) {
  const [summary, setSummary] = useState(null);
  const [error, setError] = useState(null);
  const [attempt, setAttempt] = useState(0);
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

  const reload = useCallback(() => setAttempt((n) => n + 1), []);
  const retry = () => { setBusy(true); setAttempt((n) => n + 1); };
  const hasRate = !!summary?.rate;
  const superOnly = error === 'Only super admins can see money.';

  return (
    <section className="animate-slideIn flex flex-col gap-6" aria-label="Money">
      <PageHeader
        group="Owner"
        title="Money"
        description="What came in, what the app costs to run, and the profit, in kyat. Only super admins see this page."
        actions={busy && summary ? <Spinner size={20} className="text-jade" /> : null}
      />
      {error && <LoadError message={error} onRetry={superOnly ? null : retry} />}
      {!summary && busy && <MoneySkeleton />}
      {summary && (
        <>
          <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
            <PeriodCard title="This month (so far)" period={summary.this_month} hasRate={hasRate} />
            <PeriodCard title="Last month" period={summary.last_month} hasRate={hasRate} />
            <PeriodCard title="All time" period={summary.all_time} hasRate={hasRate} />
          </div>
          <Chart months={summary.months} hasRate={hasRate} />
          <RateCard token={token} rate={summary.rate} onDone={reload} />
          <MoneyPayments token={token} estimatedRows={num(summary.estimated_rows)} onChanged={reload} />
          <MoneyBills token={token} onChanged={reload} />
        </>
      )}
    </section>
  );
}

import { useState, useEffect, useCallback } from 'react';
import { RefreshCw } from 'lucide-react';
import Bars from './Bars';
import MoneyBills from './MoneyBills';
import MoneyPayments from './MoneyPayments';
import { getMoneySummary, setRate, fmtKs } from './api';
import { useNotify } from './ui';
import { currentMonth, fmtUsd, monthText, moneyError } from './moneyFormat';
import { cardCls, fieldCls, btnPlain, btnPrimary, Field, MonthSelect, LoadError, Spinner } from './MoneyParts';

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
    <div className="flex items-baseline justify-between gap-3 text-sm">
      <dt className="text-slate-400">{label}</dt>
      <dd className="text-slate-100 font-semibold text-right">{children}</dd>
    </div>
  );
}

function PeriodCard({ title, period, hasRate }) {
  const profit = period.profit_mmk;
  return (
    <div className={cardCls}>
      <h3 className="text-sm font-semibold text-slate-400 mb-3">{title}</h3>
      <dl className="space-y-2">
        <Row label="Money in">{fmtKs(num(period.money_in_mmk))}</Row>
        {num(period.estimated_mmk) !== 0 && (
          <Row label="of which estimated"><span className="font-normal text-amber-300">{fmtKs(num(period.estimated_mmk))}</span></Row>
        )}
        <Row label="AI cost">{fmtUsd(period.ai_cost_usd)}</Row>
        <Row label="Bills">{billsText(period)}</Row>
        {hasRate && period.costs_mmk !== null && <Row label="Costs in Ks">{fmtKs(num(period.costs_mmk))}</Row>}
      </dl>
      <div className="mt-3 pt-3 border-t border-white/5 flex items-baseline justify-between gap-3">
        <span className="text-sm text-slate-400">Profit</span>
        {profit === null || profit === undefined
          ? <span className="text-sm text-slate-400">Set a rate to see profit</span>
          : <span className={`text-xl font-bold ${profit >= 0 ? 'text-emerald-400' : 'text-red-400'}`}>{fmtKs(num(profit))}</span>}
      </div>
    </div>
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
    <div className={cardCls}>
      <h3 className="text-base md:text-lg font-bold text-slate-100 mb-1">Last 12 months</h3>
      <p className="text-xs text-slate-500 mb-3">{first} to {last}, in kyat</p>
      <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-slate-400 mb-2">
        <span className="flex items-center gap-1.5"><span className="w-2.5 h-2.5 rounded-sm bg-emerald-500" aria-hidden="true" />Money in</span>
        {hasRate && <span className="flex items-center gap-1.5"><span className="w-2.5 h-2.5 rounded-sm bg-amber-500" aria-hidden="true" />Costs (AI and bills)</span>}
      </div>
      <Bars items={items} format={fmtKs} ariaLabel="Money in and costs per month" />
      {hasRate ? (
        <>
          <h4 className="text-sm font-semibold text-slate-300 mt-5 mb-2">Profit per month</h4>
          <Bars items={profit} format={fmtKs} ariaLabel="Profit per month" />
          <p className="mt-1 text-xs text-slate-500">Green is a profit, red is a loss.</p>
        </>
      ) : (
        <p className="mt-3 text-xs text-slate-400">Set a rate to see costs and profit.</p>
      )}
    </div>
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
    <section className={cardCls} aria-label="Dollar rate">
      <h3 className="text-base md:text-lg font-bold text-slate-100 mb-2">Dollar rate</h3>
      <p className="text-sm text-slate-300 mb-3">
        {rate ? `${Number(rate.mmk_per_usd).toLocaleString('en-US')} Ks per $1, from ${monthText(rate.from_month)}.` : 'No rate set yet.'}
      </p>
      {!open ? (
        <button type="button" onClick={() => setOpen(true)} className={btnPrimary}>Set new rate</button>
      ) : (
        <form onSubmit={submit} noValidate className="grid grid-cols-1 sm:grid-cols-2 gap-3">
          <Field label="Kyat per $1" htmlFor="rate-value" problem={touched ? problem : null}>
            <input id="rate-value" type="text" inputMode="decimal" maxLength={11} value={text}
              onChange={(e) => setText(e.target.value.replace(/[^\d.]/g, ''))} className={fieldCls} />
          </Field>
          <Field label="From month" htmlFor="rate-from">
            <MonthSelect id="rate-from" value={from} onChange={setFrom} />
          </Field>
          <div className="sm:col-span-2 flex gap-2">
            <button type="submit" disabled={busy} className={btnPrimary}>Save rate</button>
            <button type="button" onClick={() => setOpen(false)} className={btnPlain}>Cancel</button>
          </div>
        </form>
      )}
    </section>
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
    <section className="space-y-4 md:space-y-6" aria-label="Money">
      <h2 className="text-xl md:text-2xl font-bold text-slate-100 flex items-center gap-3">
        Money
        {busy && summary && <RefreshCw size={16} className="animate-spin text-slate-400" aria-label="Loading" />}
      </h2>
      {error && <LoadError message={error} onRetry={superOnly ? null : retry} />}
      {!summary && busy && <Spinner />}
      {summary && (
        <>
          <div className="grid grid-cols-1 lg:grid-cols-3 gap-4 md:gap-6">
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

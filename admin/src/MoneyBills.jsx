import { useState, useEffect, useCallback } from 'react';
import { getBills, addBill, changeBillPrice, stopBill, removeBill, fmtKs } from './api';
import { useConfirm, useNotify } from './ui';
import { currentMonth, fmtUsd, monthText, moneyError } from './moneyFormat';
import { cardCls, fieldCls, btnPlain, btnPrimary, btnDanger, Field, MonthSelect, LoadError, Spinner } from './MoneyParts';

const MAX_NAME = 60;

/** The amount box as { value, problem }: more than 0, under 1,000,000,000, at most 2 decimals. */
function parseBillAmount(text) {
  const t = String(text ?? '').trim();
  if (!/^\d+(\.\d{1,2})?$/.test(t)) return { value: null, problem: 'Type an amount with at most 2 decimals.' };
  const n = Number(t);
  if (n <= 0 || n >= 1e9) return { value: null, problem: 'The amount must be more than 0 and under 1,000,000,000.' };
  return { value: n, problem: null };
}

const priceText = (b) =>
  `${b.currency === 'usd' ? fmtUsd(b.amount) : fmtKs(b.amount)} a ${b.every}`;

/** amount, $ or Ks, monthly or yearly: shared by the add form and "Change price". */
function PriceFields({ idPrefix, amount, currency, every, onChange, touched }) {
  const parsed = parseBillAmount(amount);
  return (
    <>
      <Field label="Amount" htmlFor={`${idPrefix}-amount`} problem={touched ? parsed.problem : null}>
        <input id={`${idPrefix}-amount`} type="text" inputMode="decimal" maxLength={12} value={amount}
          onChange={(e) => onChange({ amount: e.target.value.replace(/[^\d.]/g, '') })} className={fieldCls} />
      </Field>
      <Field label="Currency" htmlFor={`${idPrefix}-currency`}>
        <select id={`${idPrefix}-currency`} value={currency} onChange={(e) => onChange({ currency: e.target.value })} className={fieldCls}>
          <option value="usd">$ (US dollars)</option>
          <option value="mmk">Ks (kyat)</option>
        </select>
      </Field>
      <Field label="Paid" htmlFor={`${idPrefix}-every`}>
        <select id={`${idPrefix}-every`} value={every} onChange={(e) => onChange({ every: e.target.value })} className={fieldCls}>
          <option value="month">Monthly</option>
          <option value="year">Yearly</option>
        </select>
      </Field>
    </>
  );
}

function AddBill({ token, onDone }) {
  const notify = useNotify();
  const [open, setOpen] = useState(false);
  const [f, setF] = useState({ name: '', amount: '', currency: 'usd', every: 'month', from: currentMonth() });
  const [touched, setTouched] = useState(false);
  const [busy, setBusy] = useState(false);
  const name = f.name.trim();
  const nameProblem = name.length < 1 || name.length > MAX_NAME ? `The name must be 1 to ${MAX_NAME} characters.` : null;
  const amount = parseBillAmount(f.amount);

  const submit = async (e) => {
    e.preventDefault();
    setTouched(true);
    if (nameProblem || amount.problem) return;
    setBusy(true);
    try {
      await addBill(token, { name, amount: amount.value, currency: f.currency, every: f.every, from_month: f.from });
      notify('success', 'Bill added.');
      setF({ name: '', amount: '', currency: 'usd', every: 'month', from: currentMonth() });
      setTouched(false);
      setOpen(false);
      onDone();
    } catch (err) {
      notify('error', moneyError(err, 'Could not add the bill.'));
    } finally {
      setBusy(false);
    }
  };

  if (!open) return <button type="button" onClick={() => setOpen(true)} className={btnPrimary}>Add a bill</button>;
  return (
    <form onSubmit={submit} noValidate className="p-4 rounded-xl border border-white/10 bg-slate-900/30 grid grid-cols-1 sm:grid-cols-2 gap-3">
      <Field label="Name" htmlFor="bill-name" problem={touched ? nameProblem : null}>
        <input id="bill-name" type="text" maxLength={MAX_NAME} value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} className={fieldCls} />
      </Field>
      <PriceFields idPrefix="bill-new" amount={f.amount} currency={f.currency} every={f.every} touched={touched}
        onChange={(patch) => setF({ ...f, ...patch })} />
      <Field label="From month" htmlFor="bill-from">
        <MonthSelect id="bill-from" value={f.from} onChange={(from) => setF({ ...f, from })} />
      </Field>
      <div className="sm:col-span-2 flex gap-2">
        <button type="submit" disabled={busy} className={btnPrimary}>Add bill</button>
        <button type="button" onClick={() => setOpen(false)} className={btnPlain}>Cancel</button>
      </div>
    </form>
  );
}

function BillRow({ b, token, thisMonth, onDone }) {
  const confirm = useConfirm();
  const notify = useNotify();
  const [panel, setPanel] = useState(null);   // null | 'change' | 'stop'
  const [f, setF] = useState({ amount: '', currency: b.currency, every: b.every });
  const [last, setLast] = useState(thisMonth < b.from_month ? b.from_month : thisMonth);
  const [touched, setTouched] = useState(false);
  const [busy, setBusy] = useState(false);
  const ended = b.to_month && b.to_month < thisMonth;
  const amount = parseBillAmount(f.amount);

  const open = (which) => {
    setPanel(which);
    setTouched(false);
    setF({ amount: String(b.amount), currency: b.currency, every: b.every });
  };

  const run = async (fn, okText, failText) => {
    setBusy(true);
    try { await fn(); notify('success', okText); setPanel(null); onDone(); }
    catch (err) { notify('error', moneyError(err, failText)); }
    finally { setBusy(false); }
  };

  const change = (e) => {
    e.preventDefault();
    setTouched(true);
    if (amount.problem) return;
    run(() => changeBillPrice(token, b.id, { amount: amount.value, currency: f.currency, every: f.every }),
      'Price changed from this month.', 'Could not change the price.');
  };

  const remove = async () => {
    const ok = await confirm({
      title: `Remove ${b.name}?`,
      message: 'Earlier months change too. Use Stop if you stopped paying.',
      confirmLabel: 'Remove',
      errorText: 'Could not remove the bill.',
      run: () => removeBill(token, b.id),
    });
    if (ok) { notify('success', 'Bill removed.'); onDone(); }
  };

  return (
    <li className="py-3 border-t border-white/5 first:border-t-0">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <div className="flex-1 min-w-[10rem]">
          <div className={`text-sm font-semibold ${ended ? 'text-slate-500' : 'text-slate-100'} break-words`}>{b.name}</div>
          <div className="text-xs text-slate-400">
            {priceText(b)}, from {monthText(b.from_month)}{b.to_month ? `, until ${monthText(b.to_month)}` : ''}{ended ? ' (ended)' : ''}
          </div>
        </div>
        <div className="flex flex-wrap gap-2">
          {!ended && <button type="button" onClick={() => open('change')} className={btnPlain}>Change price</button>}
          {!b.to_month && <button type="button" onClick={() => setPanel('stop')} className={btnPlain}>Stop</button>}
          <button type="button" onClick={remove} className={btnDanger}>Remove</button>
        </div>
      </div>
      {panel === 'change' && (
        <form onSubmit={change} noValidate className="mt-3 p-4 rounded-xl border border-white/10 bg-slate-900/30 grid grid-cols-1 sm:grid-cols-3 gap-3">
          <PriceFields idPrefix={`bill-${b.id}`} amount={f.amount} currency={f.currency} every={f.every} touched={touched}
            onChange={(patch) => setF({ ...f, ...patch })} />
          <p className="sm:col-span-3 text-xs text-slate-400">From this month; earlier months keep the old price.</p>
          <div className="sm:col-span-3 flex gap-2">
            <button type="submit" disabled={busy} className={btnPrimary}>Change price</button>
            <button type="button" onClick={() => setPanel(null)} className={btnPlain}>Cancel</button>
          </div>
        </form>
      )}
      {panel === 'stop' && (
        <div className="mt-3 p-4 rounded-xl border border-white/10 bg-slate-900/30 flex flex-wrap items-end gap-3">
          <Field label="Last month paid" htmlFor={`bill-${b.id}-last`}>
            <MonthSelect id={`bill-${b.id}-last`} value={last} min={b.from_month} forward={3} onChange={setLast} />
          </Field>
          <button type="button" disabled={busy} onClick={() => run(() => stopBill(token, b.id, last), 'Bill stopped.', 'Could not stop the bill.')} className={btnPrimary}>Stop bill</button>
          <button type="button" onClick={() => setPanel(null)} className={btnPlain}>Cancel</button>
        </div>
      )}
    </li>
  );
}

export default function MoneyBills({ token, onChanged }) {
  const [bills, setBills] = useState([]);
  const [loaded, setLoaded] = useState(false);
  const [error, setError] = useState(null);
  const [attempt, setAttempt] = useState(0);
  const thisMonth = currentMonth();

  useEffect(() => {
    const controller = new AbortController();
    getBills(token, controller.signal)
      .then((res) => { setBills(res); setError(null); setLoaded(true); })
      .catch((err) => {
        if (err?.name === 'AbortError') return;
        setError(moneyError(err, 'Could not load bills.'));
        setLoaded(true);
      });
    return () => controller.abort();
  }, [token, attempt]);

  const done = useCallback(() => { setAttempt((n) => n + 1); onChanged(); }, [onChanged]);
  const live = (b) => !b.to_month || b.to_month >= thisMonth;
  const sorted = [...bills].sort((a, b) => Number(live(b)) - Number(live(a)) || a.name.localeCompare(b.name) || b.from_month.localeCompare(a.from_month));

  return (
    <section className={cardCls} aria-label="Bills">
      <div className="flex flex-wrap items-center justify-between gap-3 mb-3">
        <h3 className="text-base md:text-lg font-bold text-slate-100">Bills</h3>
      </div>
      {error && <LoadError message={error} onRetry={() => { setLoaded(false); setAttempt((n) => n + 1); }} />}
      {!loaded && <Spinner />}
      {loaded && !error && bills.length === 0 && <p className="text-sm text-slate-400 mb-3">No bills yet.</p>}
      {sorted.length > 0 && (
        <ul className="mb-3">
          {sorted.map((b) => <BillRow key={b.id} b={b} token={token} thisMonth={thisMonth} onDone={done} />)}
        </ul>
      )}
      {loaded && !error && <AddBill token={token} onDone={done} />}
    </section>
  );
}

import { useState, useEffect, useCallback, useRef } from 'react';
import { Pencil, Trash2, RefreshCw } from 'lucide-react';
import { getMoneyPayments, editPaymentAmount, removePayment, repriceEstimates, parseAmount, fmtKs } from './api';
import { useConfirm, useNotify } from './ui';
import { dayText, personText, sourceBadge, moneyError } from './moneyFormat';
import { cardCls, fieldCls, btnPlain, btnPrimary, LoadError, Spinner } from './MoneyParts';

const PAGE = 50;

function PaymentRow({ p, onEdit, onRemove }) {
  const [editing, setEditing] = useState(false);
  const [text, setText] = useState('');
  const [touched, setTouched] = useState(false);
  const who = personText(p);
  const badge = sourceBadge(p);
  const parsed = parseAmount(text);
  const problem = touched ? (parsed.problem || (parsed.value === null ? 'Type an amount, 0 or more.' : null)) : null;

  const start = () => { setText(String(p.amount_mmk)); setTouched(false); setEditing(true); };
  const save = async () => {
    setTouched(true);
    if (parsed.problem || parsed.value === null) return;
    if (parsed.value === p.amount_mmk) { setEditing(false); return; }
    if (await onEdit(p, parsed.value)) setEditing(false);
  };

  return (
    <li className="py-3 border-t border-white/5 first:border-t-0">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <span className="text-xs text-slate-500 w-24 flex-shrink-0">{dayText(p.paid_at)}</span>
        <span className="flex-1 min-w-[10rem] text-sm text-slate-200 break-all">
          {who.email}
          {who.gone && <span className="text-slate-500">{who.email ? ' (deleted account)' : 'deleted account'}</span>}
        </span>
        <span className="text-xs text-slate-400">{p.plan === 'pro' ? 'Pro' : 'Plus'}, {p.months} {p.months === 1 ? 'month' : 'months'}</span>
        <span className={`px-2 py-0.5 rounded-full text-[11px] font-semibold ${badge.cls}`}>{badge.text}</span>
        {!editing && <span className="text-sm font-semibold text-slate-100 w-28 text-right">{fmtKs(p.amount_mmk)}</span>}
        {!editing && (
          <span className="flex gap-1">
            <button type="button" onClick={start} aria-label={`Edit amount of ${dayText(p.paid_at)} payment`} className="p-2 rounded-lg text-slate-400 hover:bg-white/5 hover:text-slate-100"><Pencil size={14} /></button>
            <button type="button" onClick={() => onRemove(p)} aria-label={`Remove ${dayText(p.paid_at)} payment`} className="p-2 rounded-lg text-slate-400 hover:bg-red-500/10 hover:text-red-300"><Trash2 size={14} /></button>
          </span>
        )}
      </div>
      {editing && (
        <div className="mt-2">
          <div className="flex flex-wrap items-center gap-2">
            <input
              type="text"
              inputMode="numeric"
              aria-label="Amount received in Ks"
              value={text}
              maxLength={9}
              autoFocus
              onChange={(e) => setText(e.target.value.replace(/[^\d]/g, ''))}
              onKeyDown={(e) => { if (e.key === 'Enter') save(); if (e.key === 'Escape') setEditing(false); }}
              className={`${fieldCls} !w-36`}
            />
            <span className="text-sm text-slate-400">Ks</span>
            <button type="button" onClick={save} className={btnPrimary}>Save</button>
            <button type="button" onClick={() => setEditing(false)} className={btnPlain}>Cancel</button>
          </div>
          {problem && <p className="mt-1 text-xs text-red-400">{problem}</p>}
        </div>
      )}
    </li>
  );
}

export default function MoneyPayments({ token, estimatedRows, onChanged }) {
  const confirm = useConfirm();
  const notify = useNotify();
  const [items, setItems] = useState([]);
  const [total, setTotal] = useState(0);
  const [loaded, setLoaded] = useState(false);
  const [error, setError] = useState(null);
  const [attempt, setAttempt] = useState(0);
  const [more, setMore] = useState(false);
  const count = useRef(0);   // rows on screen, for a reload that keeps them
  count.current = items.length;

  useEffect(() => {
    const controller = new AbortController();
    const limit = Math.min(200, Math.max(PAGE, count.current));
    getMoneyPayments(token, 0, limit, controller.signal)
      .then((res) => { setItems(res.items); setTotal(res.total); setError(null); setLoaded(true); })
      .catch((err) => {
        if (err?.name === 'AbortError') return;
        setError(moneyError(err, 'Could not load payments.'));
        setLoaded(true);
      });
    return () => controller.abort();
  }, [token, attempt]);

  const reload = useCallback(() => { setAttempt((n) => n + 1); onChanged(); }, [onChanged]);

  const loadMore = async () => {
    setMore(true);
    try {
      const res = await getMoneyPayments(token, items.length, PAGE);
      setItems((list) => [...list, ...res.items.filter((r) => !list.some((x) => x.id === r.id))]);
      setTotal(res.total);
    } catch (err) {
      notify('error', moneyError(err, 'Could not load more payments.'));
    } finally {
      setMore(false);
    }
  };

  const edit = async (p, amount) => {
    const ok = await confirm({
      title: 'Change this amount?',
      message: `The payment changes from ${fmtKs(p.amount_mmk)} to ${fmtKs(amount)} and is marked as typed.`,
      confirmLabel: 'Change amount',
      tone: 'warning',
      errorText: 'Could not change the amount.',
      run: () => editPaymentAmount(token, p.id, amount),
    });
    if (ok) { notify('success', 'Saved.'); reload(); }
    return ok;
  };

  const remove = async (p) => {
    const ok = await confirm({
      title: 'Remove this payment?',
      message: `Remove this payment? Money in goes down by ${fmtKs(p.amount_mmk)}.`,
      confirmLabel: 'Remove',
      errorText: 'Could not remove the payment.',
      run: () => removePayment(token, p.id),
    });
    if (ok) { notify('success', 'Payment removed.'); reload(); }
  };

  const reprice = async () => {
    let updated = 0;
    const ok = await confirm({
      title: "Re-price estimates?",
      message: 'Estimated payments that were never edited take today\'s plan prices. Payments you typed or edited are not touched.',
      confirmLabel: 'Re-price',
      tone: 'warning',
      errorText: 'Could not re-price the estimates.',
      run: async () => { updated = (await repriceEstimates(token))?.updated ?? 0; },
    });
    if (ok) {
      notify('success', updated === 0 ? 'No estimates needed a new price.' : `Re-priced ${updated} estimate${updated === 1 ? '' : 's'}.`);
      reload();
    }
  };

  return (
    <section className={cardCls} aria-label="Payments">
      <div className="flex flex-wrap items-center justify-between gap-3 mb-3">
        <h3 className="text-base md:text-lg font-bold text-slate-100">Payments</h3>
        {estimatedRows > 0 && (
          <button type="button" onClick={reprice} className={btnPlain}>Re-price estimates</button>
        )}
      </div>
      {error && <LoadError message={error} onRetry={() => { setLoaded(false); setAttempt((n) => n + 1); }} />}
      {!loaded && <Spinner />}
      {loaded && !error && items.length === 0 && <p className="text-sm text-slate-400">No payments yet.</p>}
      {items.length > 0 && (
        <ul>
          {items.map((p) => <PaymentRow key={p.id} p={p} onEdit={edit} onRemove={remove} />)}
        </ul>
      )}
      {items.length > 0 && items.length < total && (
        <div className="mt-3 flex justify-center">
          <button type="button" onClick={loadMore} disabled={more} className={`${btnPlain} flex items-center gap-2`}>
            {more && <RefreshCw size={14} className="animate-spin" />} Load more ({total - items.length} left)
          </button>
        </div>
      )}
      {items.length > 0 && <p className="mt-3 text-xs text-slate-500">Showing {items.length} of {total}.</p>}
    </section>
  );
}

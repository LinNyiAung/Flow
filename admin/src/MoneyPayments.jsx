import { useState, useEffect, useCallback, useRef } from 'react';
import { Pencil, Trash2 } from 'lucide-react';
import { getMoneyPayments, editPaymentAmount, removePayment, repriceEstimates, parseAmount, fmtKs } from './api';
import { useConfirm, useNotify } from './ui';
import { personText, sourceBadge, moneyError } from './moneyFormat';
import { fmtDay, fmtRelativeDay } from './yangonTime';
import { LoadError, Spinner } from './MoneyParts';
import { Badge, Button, Card, DataTable, EmptyState, IconButton, errorClass, inputClass } from './kit';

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
    <tr>
      <td className="whitespace-nowrap" title={fmtDay(p.paid_at)}>
        {fmtRelativeDay(p.paid_at)}
        {/* The same short reference the bookkeeping file prints ("Payment 1a2b3c4d"), so the two can be matched. */}
        <span className="block text-xs text-muted">Ref {String(p.id).slice(0, 8)}</span>
      </td>
      <td className="break-all min-w-[10rem]">
        {who.email}
        {who.gone && <span className="text-muted">{who.email ? ' (deleted account)' : 'deleted account'}</span>}
      </td>
      <td>
        <div className="flex flex-col items-start gap-0.5">
          <Badge tone={p.plan === 'pro' ? 'jade' : 'blue'}>{p.plan === 'pro' ? 'Pro' : 'Plus'}</Badge>
          <span className="text-xs text-muted whitespace-nowrap">{p.months} {p.months === 1 ? 'month' : 'months'}</span>
        </div>
      </td>
      <td className="text-right">
        {!editing ? (
          <span className="inline-flex flex-wrap items-center justify-end gap-x-2 gap-y-1">
            <Badge tone={badge.tone}>{badge.text}</Badge>
            <span className="font-bold text-ink whitespace-nowrap">{fmtKs(p.amount_mmk)}</span>
          </span>
        ) : (
          <div className="flex flex-col items-end gap-1">
            <Badge tone={badge.tone}>{badge.text}</Badge>
            <div className="flex flex-wrap items-center justify-end gap-2">
              <input
                type="text"
                inputMode="numeric"
                aria-label="Amount received in Ks"
                aria-invalid={problem ? 'true' : undefined}
                value={text}
                maxLength={9}
                autoFocus
                onChange={(e) => setText(e.target.value.replace(/[^\d]/g, ''))}
                onKeyDown={(e) => { if (e.key === 'Enter') save(); if (e.key === 'Escape') setEditing(false); }}
                className={`${inputClass} !w-32`}
              />
              <span className="text-sm text-muted">Ks</span>
              <Button size="sm" variant="primary" onClick={save}>Save</Button>
              <Button size="sm" onClick={() => setEditing(false)}>Cancel</Button>
            </div>
            {problem && <p role="alert" className={`m-0 ${errorClass}`}>{problem}</p>}
          </div>
        )}
      </td>
      <td>
        {!editing && (
          <span className="flex justify-end gap-1.5">
            <IconButton size="sm" icon={Pencil} label={`Edit amount of ${fmtDay(p.paid_at)} payment`} onClick={start} />
            <IconButton size="sm" icon={Trash2} label={`Remove ${fmtDay(p.paid_at)} payment`} onClick={() => onRemove(p)} />
          </span>
        )}
      </td>
    </tr>
  );
}

export default function MoneyPayments({ token, estimatedRows, onChanged, refresh = 0 }) {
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
  }, [token, attempt, refresh]);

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
    <Card
      title="Payments"
      subtitle="Recorded when an admin gives someone Plus or Pro"
      aria-label="Payments"
      padded={false}
      actions={estimatedRows > 0 ? <Button size="sm" onClick={reprice}>Re-price estimates</Button> : null}
    >
      {(error || !loaded || items.length === 0) && (
        <div className="px-5 pb-5 flex flex-col gap-3">
          {error && <LoadError message={error} onRetry={() => { setLoaded(false); setAttempt((n) => n + 1); }} />}
          {!loaded && <Spinner />}
          {loaded && !error && items.length === 0 && <EmptyState title="No payments yet." />}
        </div>
      )}
      {items.length > 0 && (
        <DataTable minWidth={560} aria-label="Payments">
          <thead>
            <tr>
              <th scope="col">When</th>
              <th scope="col">Person</th>
              <th scope="col">Plan</th>
              <th scope="col" className="!text-right">Amount</th>
              <th scope="col" className="!text-right">Actions</th>
            </tr>
          </thead>
          <tbody>
            {items.map((p) => <PaymentRow key={p.id} p={p} onEdit={edit} onRemove={remove} />)}
          </tbody>
        </DataTable>
      )}
      {items.length > 0 && items.length < total && (
        <div className="p-3.5 border-t border-line flex justify-center">
          <Button size="sm" busy={more} onClick={loadMore}>Load more ({total - items.length} left)</Button>
        </div>
      )}
      {items.length > 0 && <p className="m-0 px-5 py-3 border-t border-line text-xs text-muted">Showing {items.length} of {total}.</p>}
    </Card>
  );
}

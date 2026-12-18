import { useState, useEffect, useCallback } from 'react';
import { Pencil, Plus, Square, Trash2 } from 'lucide-react';
import { getBills, addBill, changeBillPrice, stopBill, removeBill, fmtKs } from './api';
import { useConfirm, useNotify } from './ui';
import { useDiscardClose } from './useDiscardClose';
import { currentMonth, monthText, moneyError } from './moneyFormat';
import { fmtUsd } from './numbers';
import { MonthSelect, LoadError, Spinner } from './MoneyParts';
import { ActionMenu, Badge, Button, Card, DataTable, EmptyState, Modal, SelectField, TextField, cx } from './kit';

const MAX_NAME = 60;

/** The amount box as { value, problem }: more than 0, under 1,000,000,000, at most 2 decimals. */
function parseBillAmount(text) {
  const t = String(text ?? '').trim();
  if (!/^\d+(\.\d{1,2})?$/.test(t)) return { value: null, problem: 'Type an amount with at most 2 decimals.' };
  const n = Number(t);
  if (n <= 0 || n >= 1e9) return { value: null, problem: 'The amount must be more than 0 and under 1,000,000,000.' };
  return { value: n, problem: null };
}

const priceText = (b) => (b.currency === 'usd' ? fmtUsd(b.amount) : fmtKs(b.amount));
const everyText = (b) => (b.every === 'year' ? 'Year' : 'Month');

/** amount, $ or Ks, monthly or yearly: shared by the add form and "Change price". */
function PriceFields({ idPrefix, amount, currency, every, onChange, touched, disabled }) {
  const parsed = parseBillAmount(amount);
  return (
    <>
      <TextField label="Amount" id={`${idPrefix}-amount`} type="text" inputMode="decimal" maxLength={12} value={amount}
        suffix={currency === 'usd' ? 'USD' : 'Ks'} disabled={disabled}
        error={touched ? parsed.problem : null}
        onChange={(e) => onChange({ amount: e.target.value.replace(/[^\d.]/g, '') })} />
      <SelectField label="Currency" id={`${idPrefix}-currency`} value={currency} disabled={disabled} onChange={(e) => onChange({ currency: e.target.value })}>
        <option value="usd">$ (US dollars)</option>
        <option value="mmk">Ks (kyat)</option>
      </SelectField>
      <SelectField label="Paid" id={`${idPrefix}-every`} value={every} disabled={disabled} onChange={(e) => onChange({ every: e.target.value })}>
        <option value="month">Monthly</option>
        <option value="year">Yearly</option>
      </SelectField>
    </>
  );
}

const emptyBill = () => ({ name: '', amount: '', currency: 'usd', every: 'month', from: currentMonth() });

function AddBillModal({ token, onClose, onDone }) {
  const notify = useNotify();
  const [start] = useState(emptyBill);
  const [f, setF] = useState(start);
  const [touched, setTouched] = useState(false);
  const [busy, setBusy] = useState(false);
  const name = f.name.trim();
  const nameProblem = name.length < 1 || name.length > MAX_NAME ? `The name must be 1 to ${MAX_NAME} characters.` : null;
  const amount = parseBillAmount(f.amount);
  const dirty = JSON.stringify(f) !== JSON.stringify(start);
  const requestClose = useDiscardClose(dirty, onClose, 'You have typed a bill that is not added yet.');

  const submit = async (e) => {
    e.preventDefault();
    setTouched(true);
    if (nameProblem || amount.problem) return;
    setBusy(true);
    try {
      await addBill(token, { name, amount: amount.value, currency: f.currency, every: f.every, from_month: f.from });
      notify('success', 'Bill added.');
      onDone();
      onClose();
    } catch (err) {
      notify('error', moneyError(err, 'Could not add the bill.'));
      setBusy(false);
    }
  };

  return (
    <Modal
      title="Add a bill"
      size="sm"
      onClose={() => { if (!busy) requestClose(); }}
      footer={(
        <>
          <Button onClick={requestClose} disabled={busy}>Cancel</Button>
          <Button type="submit" form="bill-add-form" variant="primary" icon={Plus} busy={busy}>Add bill</Button>
        </>
      )}
    >
      <form id="bill-add-form" onSubmit={submit} noValidate className="grid grid-cols-1 sm:grid-cols-2 gap-3">
        <p className="sm:col-span-2 m-0 text-[13px] text-muted">A running cost, like hosting or a phone number. It counts toward costs from the month you pick.</p>
        <TextField className="sm:col-span-2" label="Name" id="bill-name" type="text" maxLength={MAX_NAME} value={f.name}
          error={touched ? nameProblem : null} autoFocus disabled={busy} onChange={(e) => setF({ ...f, name: e.target.value })} />
        <PriceFields idPrefix="bill-new" amount={f.amount} currency={f.currency} every={f.every} touched={touched} disabled={busy}
          onChange={(patch) => setF({ ...f, ...patch })} />
        <MonthSelect label="From month" id="bill-from" value={f.from} disabled={busy} onChange={(from) => setF({ ...f, from })} />
      </form>
    </Modal>
  );
}

function ChangePriceModal({ b, token, onClose, onDone }) {
  const notify = useNotify();
  const [start] = useState(() => ({ amount: String(b.amount), currency: b.currency, every: b.every }));
  const [f, setF] = useState(start);
  const [touched, setTouched] = useState(false);
  const [busy, setBusy] = useState(false);
  const amount = parseBillAmount(f.amount);
  const dirty = JSON.stringify(f) !== JSON.stringify(start);
  const requestClose = useDiscardClose(dirty, onClose, `You have changed the price of ${b.name} but not saved it.`);

  const submit = async (e) => {
    e.preventDefault();
    setTouched(true);
    if (amount.problem) return;
    setBusy(true);
    try {
      await changeBillPrice(token, b.id, { amount: amount.value, currency: f.currency, every: f.every });
      notify('success', 'Price changed from this month.');
      onDone();
      onClose();
    } catch (err) {
      notify('error', moneyError(err, 'Could not change the price.'));
      setBusy(false);
    }
  };

  return (
    <Modal
      title={`Change the price of ${b.name}`}
      size="sm"
      onClose={() => { if (!busy) requestClose(); }}
      footer={(
        <>
          <Button onClick={requestClose} disabled={busy}>Cancel</Button>
          <Button type="submit" form={`bill-${b.id}-change`} variant="primary" busy={busy}>Change price</Button>
        </>
      )}
    >
      <form id={`bill-${b.id}-change`} onSubmit={submit} noValidate className="grid grid-cols-1 gap-3">
        <PriceFields idPrefix={`bill-${b.id}`} amount={f.amount} currency={f.currency} every={f.every} touched={touched} disabled={busy}
          onChange={(patch) => setF({ ...f, ...patch })} />
        <p className="m-0 text-[13px] text-muted">From this month; earlier months keep the old price, so past profit does not change.</p>
      </form>
    </Modal>
  );
}

function StopModal({ b, token, thisMonth, onClose, onDone }) {
  const notify = useNotify();
  const [start] = useState(() => (thisMonth < b.from_month ? b.from_month : thisMonth));
  const [last, setLast] = useState(start);
  const [busy, setBusy] = useState(false);
  const requestClose = useDiscardClose(last !== start, onClose, `You have picked a last month for ${b.name} but not stopped it.`);

  const submit = async () => {
    setBusy(true);
    try {
      await stopBill(token, b.id, last);
      notify('success', 'Bill stopped.');
      onDone();
      onClose();
    } catch (err) {
      notify('error', moneyError(err, 'Could not stop the bill.'));
      setBusy(false);
    }
  };

  return (
    <Modal
      title={`Stop ${b.name}`}
      size="sm"
      onClose={() => { if (!busy) requestClose(); }}
      footer={(
        <>
          <Button onClick={requestClose} disabled={busy}>Cancel</Button>
          <Button variant="primary" busy={busy} onClick={submit}>Stop bill</Button>
        </>
      )}
    >
      <MonthSelect label="Last month paid" id={`bill-${b.id}-last`} value={last} min={b.from_month} forward={3} disabled={busy} onChange={setLast} />
    </Modal>
  );
}

function BillRow({ b, token, thisMonth, onDone }) {
  const confirm = useConfirm();
  const notify = useNotify();
  const [panel, setPanel] = useState(null);   // null | 'change' | 'stop'
  const ended = b.to_month && b.to_month < thisMonth;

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

  const items = [
    !ended && { key: 'change', label: 'Change price', icon: Pencil, onSelect: () => setPanel('change') },
    !b.to_month && { key: 'stop', label: 'Stop bill', icon: Square, onSelect: () => setPanel('stop') },
    { key: 'remove', label: 'Remove bill', icon: Trash2, danger: true, onSelect: remove },
  ].filter(Boolean);

  return (
    <tr>
      <td>
        <div className={cx('font-bold break-words min-w-[8rem] flex flex-wrap items-center gap-2', ended ? 'text-muted' : 'text-ink')}>
          {b.name}
          {ended && <Badge tone="grey">Ended</Badge>}
        </div>
        <div className="text-xs text-muted">
          from {monthText(b.from_month)}{b.to_month ? `, until ${monthText(b.to_month)}` : ''}
        </div>
      </td>
      <td className="whitespace-nowrap">{priceText(b)}</td>
      <td className="whitespace-nowrap">{everyText(b)}</td>
      <td>
        <div className="flex justify-end">
          <ActionMenu label={`More for ${b.name}`} items={items} />
        </div>
        {panel === 'change' && <ChangePriceModal b={b} token={token} onClose={() => setPanel(null)} onDone={onDone} />}
        {panel === 'stop' && <StopModal b={b} token={token} thisMonth={thisMonth} onClose={() => setPanel(null)} onDone={onDone} />}
      </td>
    </tr>
  );
}

export default function MoneyBills({ token, onChanged, refresh = 0 }) {
  const [bills, setBills] = useState([]);
  const [loaded, setLoaded] = useState(false);
  const [error, setError] = useState(null);
  const [attempt, setAttempt] = useState(0);
  const [adding, setAdding] = useState(false);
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
  }, [token, attempt, refresh]);

  const done = useCallback(() => { setAttempt((n) => n + 1); onChanged(); }, [onChanged]);
  const live = (b) => !b.to_month || b.to_month >= thisMonth;
  const sorted = [...bills].sort((a, b) => Number(live(b)) - Number(live(a)) || a.name.localeCompare(b.name) || b.from_month.localeCompare(a.from_month));

  return (
    <Card
      title="Bills"
      subtitle="Running costs paid every month or year"
      aria-label="Bills"
      padded={false}
      actions={loaded && !error ? <Button variant="primary" size="sm" icon={Plus} onClick={() => setAdding(true)}>Add bill</Button> : null}
    >
      {adding && <AddBillModal token={token} onClose={() => setAdding(false)} onDone={done} />}
      {(error || !loaded || bills.length === 0) && (
        <div className="px-5 pb-5 flex flex-col gap-3">
          {error && <LoadError message={error} onRetry={() => { setLoaded(false); setAttempt((n) => n + 1); }} />}
          {!loaded && <Spinner />}
          {loaded && !error && bills.length === 0 && <EmptyState title="No bills yet." />}
        </div>
      )}
      {sorted.length > 0 && (
        <DataTable minWidth={420} aria-label="Bills">
          <thead>
            <tr>
              <th scope="col">Bill</th>
              <th scope="col">Price</th>
              <th scope="col">Every</th>
              <th scope="col" className="!text-right">Actions</th>
            </tr>
          </thead>
          <tbody>
            {sorted.map((b) => <BillRow key={b.id} b={b} token={token} thisMonth={thisMonth} onDone={done} />)}
          </tbody>
        </DataTable>
      )}
    </Card>
  );
}

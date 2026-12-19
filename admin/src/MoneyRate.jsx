import { useState, useEffect } from 'react';
import { getMoneyRates, setRate } from './api';
import { useNotify } from './ui';
import { currentMonth, monthText, moneyError } from './moneyFormat';
import { monthStartText, rateProblem } from './moneyFigures';
import { MonthSelect } from './MoneyParts';
import { Button, Card, DataTable, TextField } from './kit';

const ksText = (n) => `${Number(n).toLocaleString('en-US')} Ks`;

/** The dollar rate: today's rate, a box for a new one (from any month, this month by default) and every rate set so far. */
export default function MoneyRate({ token, rate, onDone, refresh = 0 }) {
  const notify = useNotify();
  const [text, setText] = useState('');
  const [from, setFrom] = useState(currentMonth());
  const [touched, setTouched] = useState(false);
  const [busy, setBusy] = useState(false);
  const [history, setHistory] = useState(null);   // null while loading, else the list
  const [historyError, setHistoryError] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const problem = rateProblem(text);
  const value = Number(text.trim());

  useEffect(() => {
    const controller = new AbortController();
    getMoneyRates(token, controller.signal)
      .then((list) => { setHistory([...list].sort((a, b) => b.from_month.localeCompare(a.from_month))); setHistoryError(false); })
      .catch((err) => { if (err?.name !== 'AbortError') setHistoryError(true); });
    return () => controller.abort();
  }, [token, attempt, refresh]);

  const submit = async (e) => {
    e.preventDefault();
    setTouched(true);
    if (problem) return;
    setBusy(true);
    try {
      await setRate(token, value, from);
      notify('success', `Rate saved: ${value.toLocaleString('en-US')} Ks per $1 from ${monthText(from)}.`);
      setText('');
      setTouched(false);
      setAttempt((n) => n + 1);
      onDone();
    } catch (err) {
      notify('error', moneyError(err, 'Could not save the rate.'));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Card title="Dollar rate" subtitle="Used to turn USD costs into kyat" aria-label="Dollar rate">
      {rate ? (
        <div className="flex flex-wrap items-baseline gap-x-2.5 gap-y-0.5 min-w-0">
          <span className="text-[26px] font-extrabold tabular-nums text-ink break-words">{ksText(rate.mmk_per_usd)}</span>
          <p className="m-0 text-[13px] font-medium leading-normal text-muted">per US dollar, from {monthText(rate.from_month)}</p>
        </div>
      ) : (
        <p className="m-0 text-sm text-body">No rate set yet.</p>
      )}
      <form onSubmit={submit} noValidate className="flex flex-wrap items-end gap-2">
        <TextField className="!w-[160px]" label="New rate" id="rate-value" type="text" inputMode="decimal" maxLength={11} placeholder="4,500"
          suffix="Ks" value={text} disabled={busy} error={touched ? problem : null}
          onChange={(e) => setText(e.target.value.replace(/[^\d.]/g, ''))} />
        <MonthSelect className="!w-[150px]" label="From month" id="rate-from" value={from} onChange={setFrom} disabled={busy} />
        <Button type="submit" variant="primary" size="sm" busy={busy} className="mb-1">Save rate</Button>
      </form>
      {historyError && (
        <p className="m-0 text-[13px] text-muted">
          Could not load the earlier rates.{' '}
          <button type="button" onClick={() => setAttempt((n) => n + 1)} className="border-0 bg-transparent p-0 text-jade font-semibold underline cursor-pointer">Try again</button>
        </p>
      )}
      {history && history.length > 0 && (
        <DataTable aria-label="Dollar rates so far">
          <thead>
            <tr>
              <th scope="col">From</th>
              <th scope="col">Rate</th>
            </tr>
          </thead>
          <tbody>
            {history.map((r) => (
              <tr key={r.id}>
                <td className="whitespace-nowrap">{monthStartText(r.from_month)}</td>
                <td className="whitespace-nowrap font-bold text-ink">{ksText(r.mmk_per_usd)}</td>
              </tr>
            ))}
          </tbody>
        </DataTable>
      )}
      {rate && (
        <p className="m-0 text-[13px] font-medium leading-normal text-muted">
          Each month&rsquo;s costs use the rate set for that month; months before the first rate use the first one.
        </p>
      )}
    </Card>
  );
}

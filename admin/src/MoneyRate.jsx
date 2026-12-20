import { useState, useEffect, useCallback } from 'react';
import { getMoneyRates, getRateChanges, setRate } from './api';
import { useNotify } from './ui';
import { currentMonth, monthText, moneyError } from './moneyFormat';
import { changesText, monthStartText, rateProblem, rateSetText } from './moneyFigures';
import { fmtDayMonth, fmtTime } from './yangonTime';
import { MonthSelect } from './MoneyParts';
import { Button, Card, DataTable, TextField } from './kit';

const ksText = (n) => `${Number(n).toLocaleString('en-US')} Ks`;
const linkClass = 'border-0 bg-transparent p-0 text-jade font-semibold underline cursor-pointer text-left';

/** One change to a month's rate: "4,450 Ks (was 4,380 Ks) · Su Myat · 1 Dec, 10:15 AM". */
const changeLine = (c) => {
  if (c.before_history) return `${ksText(c.mmk_per_usd)} \u00B7 before the change history began`;
  const was = c.previous_mmk_per_usd === null || c.previous_mmk_per_usd === undefined ? '' : ` (was ${ksText(c.previous_mmk_per_usd)})`;
  const who = c.admin_name || c.admin_email;
  return `${ksText(c.mmk_per_usd)}${was}${who ? ` \u00B7 ${who}` : ''} \u00B7 ${fmtDayMonth(c.changed_at)}, ${fmtTime(c.changed_at)}`;
};

/** The changes of one month's rate, newest first; loads when opened. */
function RateChanges({ token, month, version, onLoaded }) {
  const [state, setState] = useState({ key: null, items: null, error: false });
  const [attempt, setAttempt] = useState(0);
  const key = `${month}|${version}|${attempt}`;

  useEffect(() => {
    const controller = new AbortController();
    getRateChanges(token, month, controller.signal)
      .then((res) => { setState({ key, items: res.items ?? [], error: false }); onLoaded(month, res.items ?? []); })
      .catch((err) => { if (!controller.signal.aborted && err?.name !== 'AbortError') setState({ key, items: null, error: true }); });
    return () => controller.abort();
  }, [token, month, key, onLoaded]);

  if (state.key !== key) return <p className="m-0 text-xs text-muted" aria-busy="true">Loading the changes&hellip;</p>;
  if (state.error) {
    return (
      <p className="m-0 text-xs text-muted">
        Could not load the changes.{' '}
        <button type="button" onClick={() => setAttempt((n) => n + 1)} className={linkClass}>Try again</button>
      </p>
    );
  }
  return (
    <ul className="m-0 p-0 list-none flex flex-col gap-1 text-xs text-body" aria-label={`Changes to the ${monthText(month)} rate`}>
      {state.items.map((c) => <li key={c.id} className="min-w-0 break-words">{changeLine(c)}</li>)}
    </ul>
  );
}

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
  const [openMonth, setOpenMonth] = useState(null);   // the month whose changes are showing
  const [earlier, setEarlier] = useState({});         // month -> its loaded changes include one from before the history began
  const onLoaded = useCallback((m, items) => setEarlier((e) => ({ ...e, [m]: items.some((c) => c.before_history) })), []);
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

  const currentRow = rate && history ? history.find((r) => r.from_month === rate.from_month) : null;
  const setByText = currentRow?.set_by || currentRow?.set_by_name ? rateSetText(currentRow) : '';
  const anyEarlier = Object.values(earlier).some(Boolean);

  return (
    <Card title="Dollar rate" subtitle="Used to turn USD costs into kyat" aria-label="Dollar rate">
      {rate ? (
        <div className="flex flex-wrap items-baseline gap-x-2.5 gap-y-0.5 min-w-0">
          <span className="text-[26px] font-extrabold tabular-nums text-ink break-words">{ksText(rate.mmk_per_usd)}</span>
          <p className="m-0 text-[13px] font-medium leading-normal text-muted">
            per US dollar, from {monthText(rate.from_month)}{setByText && ` \u00B7 ${setByText}`}
          </p>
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
              <th scope="col">Set by</th>
            </tr>
          </thead>
          <tbody>
            {history.map((r) => {
              const changes = changesText(r.changes);
              const open = openMonth === r.from_month;
              const who = r.set_by_name || r.set_by;
              return [
                <tr key={r.id}>
                  <td className="whitespace-nowrap">{monthStartText(r.from_month)}</td>
                  <td className="whitespace-nowrap font-bold text-ink">{ksText(r.mmk_per_usd)}</td>
                  <td className="min-w-0 max-w-[170px]">
                    {who && <span className="block truncate" title={who}>{who}</span>}
                    {r.set_at && <span className="block text-xs text-muted whitespace-nowrap">{fmtDayMonth(r.set_at)}</span>}
                    {changes && (
                      <button type="button" aria-expanded={open} onClick={() => setOpenMonth(open ? null : r.from_month)} className={`${linkClass} text-xs`}>
                        {changes}
                      </button>
                    )}
                  </td>
                </tr>,
                open && (
                  <tr key={`${r.id}-changes`}>
                    <td colSpan={3}><RateChanges token={token} month={r.from_month} version={`${attempt}|${refresh}`} onLoaded={onLoaded} /></td>
                  </tr>
                ),
              ];
            })}
          </tbody>
        </DataTable>
      )}
      {rate && (
        <p className="m-0 text-[13px] font-medium leading-normal text-muted">
          Each month&rsquo;s costs use the rate set for that month; months before the first rate use the first one.
        </p>
      )}
      {anyEarlier && (
        <p className="m-0 text-[13px] font-medium leading-normal text-muted">Earlier changes to a month are in the Activity log.</p>
      )}
    </Card>
  );
}

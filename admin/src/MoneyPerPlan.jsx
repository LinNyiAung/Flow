import { useEffect, useState } from 'react';
import { getPerPlan, fmtKs } from './api';
import { currentMonth, moneyError } from './moneyFormat';
import { fmtUsd } from './numbers';
import { PLAN_ROW_LABELS, monthName, perPersonUsd, perPlanNote } from './moneyFigures';
import { LoadError, MonthSelect } from './MoneyParts';
import { Card, DataTable, Skeleton, cx } from './kit';

const DASH = '\u2014';
const isNum = (v) => typeof v === 'number' && Number.isFinite(v);
const count = (v) => (Number(v) || 0).toLocaleString('en-US');

/** A kyat figure; "Set a rate" when the month has no rate (the server sends null then). */
const Kyat = ({ value, hasRate, className }) => {
  if (isNum(value)) return <span className={cx('tabular-nums', className)}>{fmtKs(value)}</span>;
  return <span className="text-muted">{hasRate ? DASH : 'Set a rate'}</span>;
};

/**
 * Per plan (super admin): for one month, what each plan brings in, what its people cost in AI, and the profit per
 * person once the month's bills are shared out. The month's bills here are all bills in kyat (dollar bills at the
 * month's rate), shared by number of people.
 */
export default function MoneyPerPlan({ token, refresh = 0 }) {
  const [month, setMonth] = useState(currentMonth);
  const [attempt, setAttempt] = useState(0);
  const [state, setState] = useState({ key: null, data: null, error: null });

  const key = `${month}|${attempt}|${refresh}`;
  const loading = state.key !== key;

  useEffect(() => {
    const controller = new AbortController();
    getPerPlan(token, month, controller.signal)
      .then((data) => setState({ key, data, error: null }))
      .catch((err) => {
        if (controller.signal.aborted || err?.name === 'AbortError') return;
        setState({ key, data: null, error: moneyError(err, 'Could not load the figures per plan.') });
      });
    return () => controller.abort();
  }, [token, month, key]);

  const data = loading ? null : state.data;
  const error = loading ? null : state.error;
  const hasRate = !!data?.rate;
  const name = monthName(month);
  const thisMonth = month === currentMonth();
  const soFar = data ? data.so_far : thisMonth;
  const subtitle = `${name} ${month.slice(0, 4)}${soFar ? ' so far' : ''} \u00B7 is each plan paying for itself?`;
  const unlinkedUsd = data?.unlinked?.ai_cost_usd;

  return (
    <Card title="Per plan" subtitle={subtitle} aria-label="Per plan">
      <MonthSelect className="!w-[170px]" label="Month" id="per-plan-month" value={month} onChange={setMonth} back={24} forward={0} />
      {error && <LoadError message={error} onRetry={() => setAttempt((n) => n + 1)} />}
      {!error && !data && (
        <div aria-busy="true" aria-label="Loading" className="flex flex-col gap-3">
          <Skeleton className="h-4 w-full" />
          <Skeleton className="h-4 w-4/5" />
          <Skeleton className="h-4 w-3/5" />
        </div>
      )}
      {data && (
        <>
          <DataTable minWidth={540} className="[&_th]:!px-3 [&_td]:!px-3" aria-label={`Money and AI cost per plan, ${name}`}>
            <thead>
              <tr>
                <th scope="col" className="!text-left">Plan</th>
                <th scope="col" className="!text-right">People</th>
                <th scope="col" className="!text-right">Money in</th>
                <th scope="col" className="!text-right">AI cost</th>
                <th scope="col" className="!text-right" title="AI cost per person">AI / person</th>
                <th scope="col" className="!text-right" title="Profit per person">Profit / person</th>
              </tr>
            </thead>
            <tbody>
              {data.rows.map((r) => {
                const loss = isNum(r.profit_per_person_mmk) && r.profit_per_person_mmk < 0;
                return (
                  <tr key={r.plan}>
                    <td className="font-bold text-ink whitespace-nowrap">{PLAN_ROW_LABELS[r.plan] ?? r.plan}</td>
                    <td className="text-right tabular-nums">{count(r.people)}</td>
                    <td className="text-right whitespace-nowrap">{fmtKs(Number(r.money_in_mmk) || 0)}</td>
                    <td className="text-right whitespace-nowrap">
                      <span className="tabular-nums">{fmtUsd(r.ai_cost_usd)}</span>
                      <span className="block text-xs text-muted"><Kyat value={r.ai_cost_mmk} hasRate={hasRate} /></span>
                    </td>
                    <td className="text-right whitespace-nowrap tabular-nums">{perPersonUsd(r.ai_cost_per_person_usd)}</td>
                    <td className={cx('text-right whitespace-nowrap font-bold', loss ? 'text-red' : 'text-ink')}>
                      <Kyat value={r.profit_per_person_mmk} hasRate={hasRate} />
                    </td>
                  </tr>
                );
              })}
              {Number(unlinkedUsd) > 0 && (
                <tr>
                  <td className="font-bold text-ink whitespace-nowrap" title="Deleted accounts, or family books with no active owner">No current owner</td>
                  <td className="text-right text-muted">{DASH}</td>
                  <td className="text-right text-muted">{DASH}</td>
                  <td className="text-right whitespace-nowrap">
                    <span className="tabular-nums">{fmtUsd(unlinkedUsd)}</span>
                    <span className="block text-xs text-muted"><Kyat value={data.unlinked.ai_cost_mmk} hasRate={hasRate} /></span>
                  </td>
                  <td className="text-right text-muted">{DASH}</td>
                  <td className="text-right text-muted">{DASH}</td>
                </tr>
              )}
            </tbody>
          </DataTable>
          <p className="m-0 text-xs font-medium text-muted leading-normal">{perPlanNote(data)}</p>
        </>
      )}
    </Card>
  );
}

import Bars from './Bars';
import { fmtKs } from './api';
import { monthText } from './moneyFormat';
import { axisTop, barPercent, barTitle, chartSubtitle, monthShort, tickText } from './moneyFigures';
import { Card } from './kit';

const num = (v) => Number(v) || 0;
const PLOT_HEIGHT = 180;

/** The "Last 12 months" card: money in and costs side by side for each month, in millions of kyat, and (with a rate) the profit of each month. */
export default function MoneyChart({ months, hasRate }) {
  const list = Array.isArray(months) ? months : [];
  const costOf = (m) => (hasRate ? num(m.costs_mmk) : 0);
  const top = axisTop(Math.max(0, ...list.map((m) => Math.max(num(m.money_in_mmk), costOf(m)))));
  const ticks = [top, top / 2, 0];
  const profit = hasRate
    ? list.map((m) => ({ label: monthText(m.month), value: num(m.profit_mmk), tone: num(m.profit_mmk) >= 0 ? 'emerald' : 'rose' }))
    : [];

  return (
    <Card
      title="Last 12 months"
      subtitle={chartSubtitle(list, hasRate)}
      actions={(
        <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-[13px] font-semibold text-body">
          <span className="flex items-center gap-1.5"><span className="w-2.5 h-2.5 rounded-[3px] bg-chart-1" aria-hidden="true" />Money in</span>
          {hasRate && <span className="flex items-center gap-1.5"><span className="w-2.5 h-2.5 rounded-[3px] bg-chart-2" aria-hidden="true" />Costs (AI and bills)</span>}
        </div>
      )}
    >
      {list.length === 0 ? (
        <p className="m-0 text-sm text-muted">No figures yet.</p>
      ) : (
        <div role="group" aria-label="Money in and costs per month, in millions of kyat" className="flex gap-2">
          <div aria-hidden="true" className="flex flex-col justify-between text-[11px] font-semibold text-muted w-6 text-right flex-shrink-0" style={{ height: PLOT_HEIGHT }}>
            {ticks.map((t, i) => <span key={i} className="leading-none">{tickText(t)}</span>)}
          </div>
          <div className="flex-1 min-w-0 flex gap-1 sm:gap-1.5 border-t border-dashed border-line">
            {list.map((m) => {
              const title = barTitle(m, hasRate, monthText(m.month));
              return (
                <button
                  key={m.month}
                  type="button"
                  title={title}
                  aria-label={title}
                  className="flex-1 min-w-0 p-0 border-0 bg-transparent cursor-default rounded-sm flex flex-col items-center gap-1.5 hover:bg-hover focus-visible:bg-hover focus-visible:outline focus-visible:outline-2 focus-visible:outline-jade"
                >
                  <span className="w-full flex items-end justify-center gap-0.5" style={{ height: PLOT_HEIGHT }}>
                    <span className="block w-[38%] max-w-[18px] bg-chart-1 rounded-t-[4px]" style={{ height: `${barPercent(m.money_in_mmk, top)}%`, minHeight: num(m.money_in_mmk) > 0 ? 2 : 0 }} />
                    {hasRate && (
                      <span className="block w-[38%] max-w-[18px] bg-chart-2 rounded-t-[4px]" style={{ height: `${barPercent(costOf(m), top)}%`, minHeight: costOf(m) > 0 ? 2 : 0 }} />
                    )}
                  </span>
                  <span className="text-[10px] sm:text-xs font-semibold text-muted">{monthShort(m.month)}</span>
                </button>
              );
            })}
          </div>
        </div>
      )}
      {hasRate && list.length > 0 && (
        <>
          <h3 className="m-0 mt-1 text-sm font-bold text-ink">Profit per month</h3>
          <Bars items={profit} format={fmtKs} ariaLabel="Profit per month" />
          <p className="m-0 text-xs text-muted">Green is a profit, red is a loss.</p>
        </>
      )}
    </Card>
  );
}

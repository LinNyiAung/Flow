import { countAxisTop } from './renewalsShared';

const PLOT_HEIGHT = 180;
const num = (v) => Number(v) || 0;

const barTitle = (m) => {
  if (m.empty) return `${m.label}: not known, before the plan history began`;
  const when = m.soFar ? `${m.label} (so far)` : m.label;
  return `${when}: ${num(m.plus).toLocaleString('en-US')} Plus, ${num(m.pro).toLocaleString('en-US')} Pro`;
};

/**
 * Paid people at the end of each month, Plus (chart-2, gold) under Pro (chart-1, jade), as in the plan badges in one stacked bar, with a 3-tick axis. A
 * month before the plan history began has no count and is drawn as a dashed outline. `months` is the output of
 * `paidChartMonths` (renewalsShared.js).
 */
const PaidChart = ({ months, ariaLabel }) => {
  const top = countAxisTop(Math.max(0, ...months.filter((m) => !m.empty).map((m) => num(m.plus) + num(m.pro))));
  const ticks = [top, top / 2, 0];
  return (
    <div>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-[13px] font-semibold text-body mb-3">
        <span className="flex items-center gap-1.5"><span className="w-2.5 h-2.5 rounded-[3px] bg-chart-2" aria-hidden="true" />Plus</span>
        <span className="flex items-center gap-1.5"><span className="w-2.5 h-2.5 rounded-[3px] bg-chart-1" aria-hidden="true" />Pro</span>
      </div>
      <div role="group" aria-label={ariaLabel} className="flex gap-2">
        <div aria-hidden="true" className="flex flex-col justify-between text-[11px] font-semibold text-muted w-8 text-right flex-shrink-0" style={{ height: PLOT_HEIGHT }}>
          {ticks.map((t, i) => <span key={i} className="leading-none">{Math.round(t).toLocaleString('en-US')}</span>)}
        </div>
        <div className="flex-1 min-w-0 flex gap-1 sm:gap-1.5 border-t border-dashed border-line">
          {months.map((m) => {
            const title = barTitle(m);
            return (
              <div
                key={m.month}
                role="img"
                title={title}
                aria-label={title}
                className="flex-1 min-w-0 rounded-sm flex flex-col items-center gap-1.5 hover:bg-hover"
              >
                <span className="w-full flex items-end justify-center" style={{ height: PLOT_HEIGHT }}>
                  {m.empty ? (
                    <span className="block w-[60%] max-w-[26px] h-full rounded-t-[4px] border border-dashed border-line" />
                  ) : (
                    <span className="w-[60%] max-w-[26px] flex flex-col-reverse justify-start" style={{ height: `${((num(m.plus) + num(m.pro)) / top) * 100}%`, minHeight: num(m.plus) + num(m.pro) > 0 ? 2 : 0 }}>
                      {/* Round whichever segment is on top: Pro, or Plus when the month has no Pro. */}
                      <span className={`block w-full bg-chart-2${num(m.pro) > 0 ? '' : ' rounded-t-[4px]'}`} style={{ flexGrow: num(m.plus), flexBasis: 0 }} />
                      <span className="block w-full bg-chart-1 rounded-t-[4px]" style={{ flexGrow: num(m.pro), flexBasis: 0 }} />
                    </span>
                  )}
                </span>
                <span className="text-[10px] sm:text-xs font-semibold text-muted">{m.label}</span>
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
};

export default PaidChart;

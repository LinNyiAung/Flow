import { useState, useEffect } from 'react';
import { RefreshCw } from 'lucide-react';
import { getTrends, errorMessage } from './api';
import { Card, ErrorState, Segmented, Skeleton } from './kit';
import { axisLabels, chartAriaLabel, chartSubtitle, chartWindow, fmtIsoDay, niceMax } from './overviewHelpers';
import { fmtCount } from './numbers';

const SERIES = {
  signups: { title: 'Sign-ups per day', noun: (n) => (n === 1 ? 'sign-up' : 'sign-ups'), totalText: 'in total' },
  active: { title: 'Active users per day', noun: (n) => (n === 1 ? 'person' : 'people'), totalText: 'different people' },
};

/** The bars: dashed gridlines at the top, middle and bottom, a 3-tick y-axis and three x labels. The last bar is the full colour, the others a little lighter. */
function SignupsChart({ items, noun, ariaLabel, dim }) {
  const year = items.length ? Number(String(items[items.length - 1].date).slice(0, 4)) : 0;
  const max = Math.max(0, ...items.map((p) => Number(p.count) || 0));
  const top = niceMax(max);   // with all zeros this is 4: the baseline and the ticks still draw, no bar does
  const labels = axisLabels(items, year);
  const gap = items.length > 45 ? 'gap-px' : 'gap-[3px]';
  // The y-axis column is as wide as its widest label (a 4-digit label must not run into the bars).
  const axis = [fmtCount(top), fmtCount(top / 2), '0'];
  const axisWidth = `${Math.max(3, ...axis.map((s) => s.length))}ch`;   // at least 3ch, about what a 2-digit label took before
  return (
    <div role="img" aria-label={ariaLabel} className={`flex flex-col gap-2 transition-opacity ${dim ? 'opacity-60' : ''}`}>
      <div className="relative h-[180px] flex gap-2">
        <div style={{ width: axisWidth }} className="flex flex-col flex-shrink-0 justify-between h-[180px] text-[11px] font-semibold text-muted text-right tabular-nums" aria-hidden="true">
          <span className="-translate-y-1.5">{axis[0]}</span>
          <span>{axis[1]}</span>
          <span className="translate-y-1.5">0</span>
        </div>
        <div className="relative flex-1 h-[180px]" aria-hidden="true">
          <div className="absolute left-0 right-0 top-0 border-t border-dashed border-track" />
          <div className="absolute left-0 right-0 top-[90px] border-t border-dashed border-track" />
          <div className={`absolute inset-0 flex items-end ${gap} border-b border-outline`}>
            {items.map((p, i) => {
              const count = Number(p.count) || 0;
              const isLast = i === items.length - 1;
              return (
                <div key={`${p.date}-${i}`} title={`${fmtIsoDay(p.date, year)}: ${fmtCount(count)} ${noun(count)}`} className="flex-1 h-full flex items-end min-w-0">
                  <div
                    className={`w-full rounded-t-[4px] ${isLast ? 'bg-chart-1' : 'bg-chart-1 opacity-70'}`}
                    style={{ height: count > 0 ? `${Math.max(2, (count / top) * 100)}%` : 0 }}
                  />
                </div>
              );
            })}
          </div>
        </div>
      </div>
      {labels.length > 0 && (
        <div style={{ paddingLeft: `calc(${axisWidth} + 8px)` }} className="flex justify-between text-xs font-semibold text-muted" aria-hidden="true">
          {labels.map((l, i) => <span key={`${l}-${i}`}>{l}</span>)}
        </div>
      )}
    </div>
  );
}

/**
 * The Overview chart card: sign-ups or active people per day. `range` is 7, 30 or 90 days; the server answers 30 or 90,
 * so 7 days shows the last 7 bars of the 30-day answer. `active7` is the distinct count of people active in 7 days.
 * `reloadKey` changes when the page's Reload is pressed.
 */
export default function Trends({ token, range = 30, active7 = null, reloadKey = 0 }) {
  const [series, setSeries] = useState('signups');
  const [attempt, setAttempt] = useState(0);
  const [data, setData] = useState(null);   // the last good answer; stays on screen while the next one loads
  const [done, setDone] = useState({ key: null, error: null });
  const fetchDays = range === 90 ? 90 : 30;
  const key = `${fetchDays}|${attempt}|${reloadKey}`;
  const loading = done.key !== key;
  const error = loading ? null : done.error;

  useEffect(() => {
    const controller = new AbortController();
    getTrends(token, fetchDays, controller.signal)
      .then((res) => { setData(res); setDone({ key, error: null }); })
      .catch((err) => {
        if (err?.name === 'AbortError') return;
        setDone({ key, error: errorMessage(err, 'Could not load trends.') });
      });
    return () => controller.abort();
  }, [token, fetchDays, key]);

  const meta = SERIES[series];
  const picker = (
    <div className="flex items-center gap-3">
      {loading && data && <RefreshCw size={16} role="status" className="animate-spin text-muted" aria-label="Loading" />}
      <Segmented
        label="Chart"
        value={series}
        onChange={setSeries}
        options={[{ value: 'signups', label: 'Sign-ups' }, { value: 'active', label: 'Active users' }]}
      />
    </div>
  );

  if (!data) {
    return (
      <Card title={meta.title} actions={picker} aria-busy={loading}>
        {error
          ? <ErrorState title={error} onRetry={() => setAttempt((n) => n + 1)} />
          : <Skeleton className="h-[200px] w-full" />}
      </Card>
    );
  }

  const win = chartWindow(data, series, range, active7);
  return (
    <Card
      title={meta.title}
      subtitle={chartSubtitle({ days: win.days, total: win.total, prevTotal: win.prevTotal, totalText: meta.totalText })}
      actions={picker}
    >
      {error && <ErrorState title={error} onRetry={() => setAttempt((n) => n + 1)} />}
      <SignupsChart
        items={win.items}
        noun={meta.noun}
        ariaLabel={chartAriaLabel(meta.title, win.items)}
        dim={loading}
      />
    </Card>
  );
}

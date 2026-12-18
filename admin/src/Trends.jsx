import { useState, useEffect } from 'react';
import { RefreshCw } from 'lucide-react';
import Bars from './Bars';
import { getTrends, errorMessage } from './api';
import { Card, ErrorState, Segmented, Skeleton } from './kit';

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

/** "2026-12-01" -> "1 Dec 2026", without going through a Date (no time-zone shift). */
const fmtDay = (iso) => {
  const [y, m, d] = String(iso).split('-').map(Number);
  return `${d} ${MONTHS[m - 1]} ${y}`;
};

const fmtCount = (n) => (Number(n) || 0).toLocaleString('en-US');

/** "+18% vs previous 30 days", "new" when the previous period was 0, "no change" when both are 0. */
function changeText(total, prevTotal, days) {
  if (prevTotal === 0) return total > 0 ? 'new' : 'no change';
  const pct = Math.round(((total - prevTotal) / prevTotal) * 100);
  const sign = pct > 0 ? '+' : '';   // a negative number already carries its "-"
  return `${sign}${pct}% vs previous ${days} days`;
}

function TrendBlock({ title, items, total, prevTotal, days, tone, dim }) {
  const change = changeText(total, prevTotal, days);
  const changeColor = change.startsWith('+') || change === 'new'
    ? 'text-jade'
    : change.startsWith('-') ? 'text-red' : 'text-muted';
  return (
    <Card title={title}>
      <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1 -mt-1">
        <span className="text-[28px] leading-tight font-extrabold tracking-[-0.5px] text-ink tabular-nums">{fmtCount(total)}</span>
        <span className="text-[13px] text-muted">last {days} days</span>
        <span className={`text-[13px] font-bold ${changeColor}`}>{change}</span>
      </div>
      <div className={dim ? 'opacity-60 transition-opacity' : 'transition-opacity'}>
        <Bars
          items={items.map((p) => ({ label: fmtDay(p.date), value: p.count, tone }))}
          height={180}
          ariaLabel={`${title}, last ${days} days`}
        />
      </div>
    </Card>
  );
}

export default function Trends({ token }) {
  const [days, setDays] = useState(30);
  const [attempt, setAttempt] = useState(0);
  const [data, setData] = useState(null);   // the last good answer; stays on screen while the next one loads
  const [done, setDone] = useState({ key: null, error: null });
  const key = `${days}|${attempt}`;
  const loading = done.key !== key;
  const error = loading ? null : done.error;

  useEffect(() => {
    const controller = new AbortController();
    getTrends(token, days, controller.signal)
      .then((res) => { setData(res); setDone({ key, error: null }); })
      .catch((err) => {
        if (err?.name === 'AbortError') return;
        setDone({ key, error: errorMessage(err, 'Could not load trends.') });
      });
    return () => controller.abort();
  }, [token, days, key]);

  return (
    <section className="flex flex-col gap-4" aria-label="Trends">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="m-0 text-base font-bold text-ink flex items-center gap-3">
          Trends
          {loading && data && <RefreshCw size={16} className="animate-spin text-muted" aria-label="Loading" />}
        </h2>
        <Segmented
          label="Period"
          value={days}
          onChange={setDays}
          options={[{ value: 30, label: '30 days' }, { value: 90, label: '90 days' }]}
        />
      </div>

      {error && <ErrorState title={error} onRetry={() => setAttempt((n) => n + 1)} />}

      {!data && loading && (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-4" aria-busy="true">
          {[0, 1].map((i) => (
            <Card key={i}>
              <Skeleton className="h-3 w-1/3" />
              <Skeleton className="h-7 w-1/4" />
              <Skeleton className="h-[180px] w-full" />
            </Card>
          ))}
        </div>
      )}

      {data && (
        <>
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            <TrendBlock
              title="Sign-ups per day"
              items={data.signups}
              total={data.signups_total}
              prevTotal={data.signups_prev_total}
              days={data.days}
              tone="chart1"
              dim={loading}
            />
            <TrendBlock
              title="Active users per day"
              items={data.active}
              total={data.active_total}
              prevTotal={data.active_prev_total}
              days={data.days}
              tone="chart2"
              dim={loading}
            />
          </div>
          <p className="m-0 text-xs text-muted">Counts are of current accounts; deleted accounts drop out.</p>
        </>
      )}
    </section>
  );
}

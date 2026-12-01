import { useState, useEffect } from 'react';
import { AlertCircle, RefreshCw } from 'lucide-react';
import Bars from './Bars';
import { getTrends, errorMessage } from './api';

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
    ? 'text-emerald-400'
    : change.startsWith('-') ? 'text-rose-400' : 'text-slate-400';
  return (
    <div className="bg-gradient-to-br from-slate-800/60 to-slate-700/30 p-5 md:p-6 rounded-2xl border border-white/5 min-w-0">
      <h3 className="text-base md:text-lg font-bold text-slate-100 mb-3">{title}</h3>
      <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1 mb-4">
        <span className="text-3xl font-bold text-slate-100">{fmtCount(total)}</span>
        <span className="text-sm text-slate-400">last {days} days</span>
        <span className={`text-sm font-semibold ${changeColor}`}>{change}</span>
      </div>
      <div className={dim ? 'opacity-60 transition-opacity' : 'transition-opacity'}>
        <Bars
          items={items.map((p) => ({ label: fmtDay(p.date), value: p.count, tone }))}
          ariaLabel={`${title}, last ${days} days`}
        />
      </div>
    </div>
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
    <section className="mt-8 md:mt-10" aria-label="Trends">
      <div className="flex flex-wrap items-center justify-between gap-3 mb-4">
        <h2 className="text-xl md:text-2xl font-bold text-slate-100 flex items-center gap-3">
          Trends
          {loading && data && <RefreshCw size={16} className="animate-spin text-slate-400" aria-label="Loading" />}
        </h2>
        <div className="inline-flex rounded-xl border border-white/10 overflow-hidden" role="group" aria-label="Period">
          {[30, 90].map((d) => (
            <button
              key={d}
              type="button"
              onClick={() => setDays(d)}
              aria-pressed={days === d}
              className={`px-4 py-2 text-sm font-semibold transition-colors ${days === d ? 'bg-blue-500/20 text-blue-300' : 'text-slate-400 hover:bg-white/5'}`}
            >
              {d} days
            </button>
          ))}
        </div>
      </div>

      {error && (
        <div className="mb-4 p-4 bg-red-500/5 border border-red-500/20 rounded-2xl flex flex-col md:flex-row md:items-center gap-3">
          <AlertCircle size={20} className="text-red-400 flex-shrink-0" />
          <div className="flex-1 text-sm text-red-300">{error}</div>
          <button
            type="button"
            onClick={() => setAttempt((n) => n + 1)}
            className="px-4 py-2 bg-red-500/15 border border-red-500/30 rounded-lg text-red-300 text-sm font-semibold hover:bg-red-500/25 transition-colors flex items-center gap-2 self-start md:self-auto"
          >
            <RefreshCw size={14} /> Retry
          </button>
        </div>
      )}

      {!data && loading && (
        <div className="p-12 flex items-center justify-center"><RefreshCw size={28} className="animate-spin text-blue-500" /></div>
      )}

      {data && (
        <>
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4 md:gap-6">
            <TrendBlock
              title="Sign-ups per day"
              items={data.signups}
              total={data.signups_total}
              prevTotal={data.signups_prev_total}
              days={data.days}
              tone="blue"
              dim={loading}
            />
            <TrendBlock
              title="Active users per day"
              items={data.active}
              total={data.active_total}
              prevTotal={data.active_prev_total}
              days={data.days}
              tone="emerald"
              dim={loading}
            />
          </div>
          <p className="mt-3 text-xs text-slate-500">Counts are of current accounts; deleted accounts drop out.</p>
        </>
      )}
    </section>
  );
}

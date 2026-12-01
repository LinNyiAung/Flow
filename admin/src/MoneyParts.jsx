import { useMemo } from 'react';
import { AlertCircle, RefreshCw } from 'lucide-react';
import { monthOptions, monthText } from './moneyFormat';

export const fieldCls = 'w-full min-w-0 px-3 py-2.5 bg-slate-900/50 border border-slate-600/30 rounded-xl text-slate-100 text-sm outline-none focus:border-blue-500 disabled:opacity-60';
export const cardCls = 'bg-gradient-to-br from-slate-800/60 to-slate-700/30 p-5 md:p-6 rounded-2xl border border-white/5 min-w-0';
export const btnCls = 'px-3 py-2 rounded-lg text-sm font-semibold border transition-colors disabled:opacity-50';
export const btnPlain = `${btnCls} bg-slate-500/10 border-slate-500/30 text-slate-300 hover:bg-slate-500/20`;
export const btnPrimary = `${btnCls} bg-blue-500/20 border-blue-500/30 text-blue-300 hover:bg-blue-500/30`;
export const btnDanger = `${btnCls} bg-red-500/10 border-red-500/30 text-red-300 hover:bg-red-500/20`;

/** A labelled form field; `problem` shows under it. */
export const Field = ({ label, htmlFor, problem, children }) => (
  <div className="min-w-0">
    <label htmlFor={htmlFor} className="block text-xs font-semibold text-slate-400 mb-1">{label}</label>
    {children}
    {problem && <p className="mt-1 text-xs text-red-400">{problem}</p>}
  </div>
);

/** A month picker: a select of recent months (a month input is not supported everywhere). `min` hides earlier months. */
export const MonthSelect = ({ id, value, onChange, min, back = 24, forward = 1, label }) => {
  const options = useMemo(() => {
    const list = monthOptions(back, forward).filter((m) => !min || m >= min);
    return list.includes(value) || !value ? list : [...list, value];
  }, [back, forward, min, value]);
  return (
    <select id={id} aria-label={label} value={value} onChange={(e) => onChange(e.target.value)} className={fieldCls}>
      {options.map((m) => <option key={m} value={m}>{monthText(m)}</option>)}
    </select>
  );
};

/** A failed load, with Retry. */
export const LoadError = ({ message, onRetry }) => (
  <div className="p-4 bg-red-500/5 border border-red-500/20 rounded-2xl flex flex-col md:flex-row md:items-center gap-3">
    <AlertCircle size={20} className="text-red-400 flex-shrink-0" />
    <div className="flex-1 text-sm text-red-300">{message}</div>
    {onRetry && (
      <button type="button" onClick={onRetry} className="px-4 py-2 bg-red-500/15 border border-red-500/30 rounded-lg text-red-300 text-sm font-semibold hover:bg-red-500/25 transition-colors flex items-center gap-2 self-start md:self-auto">
        <RefreshCw size={14} /> Retry
      </button>
    )}
  </div>
);

export const Spinner = () => (
  <div className="p-8 flex items-center justify-center"><RefreshCw size={24} className="animate-spin text-blue-500" aria-label="Loading" /></div>
);

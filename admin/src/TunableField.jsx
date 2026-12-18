import { AlertCircle, AlertTriangle, RotateCcw } from 'lucide-react';
import { Badge, Button, inputClass } from './kit';
import { currenciesOf, allowedText, formatValue, timeOptions } from './tunablesShared';

/** One setting: label, note, input by kind, default / allowed text, and "Use default". */
const TunableField = ({ setting: s, draft, onChange, disabled, error, serverNow, changed, canReset, onUseDefault }) => {
  const id = `tunable-${s.key}`;
  const invalid = !!error;

  let input;
  if (s.kind === 'amounts') {
    input = (
      <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
        {currenciesOf(s).map(({ code: c }) => (
          <div key={c} className="min-w-0">
            <label htmlFor={`${id}-${c}`} className="block text-[11px] font-bold text-body mb-1">{c.toUpperCase()}</label>
            <input id={`${id}-${c}`} type="number" inputMode="decimal" min={0} step="any" value={draft[c] ?? ''} disabled={disabled}
              aria-invalid={invalid} onChange={(e) => onChange({ ...draft, [c]: e.target.value })} className={inputClass} />
          </div>
        ))}
      </div>
    );
  } else if (s.kind === 'time') {
    input = (
      <select id={id} value={draft} disabled={disabled} aria-invalid={invalid}
        onChange={(e) => onChange(e.target.value)} className={`${inputClass} md:max-w-[12rem]`}>
        {timeOptions(s).map((t) => <option key={t} value={t}>{t}</option>)}
      </select>
    );
  } else if (s.kind === 'day_list') {
    input = (
      <input id={id} type="text" inputMode="numeric" placeholder="14, 7, 3, 1" value={draft} disabled={disabled}
        aria-invalid={invalid} onChange={(e) => onChange(e.target.value)} className={`${inputClass} md:max-w-xs`} />
    );
  } else {
    input = (
      <input id={id} type="number" inputMode="decimal" min={s.min} max={s.max} step={s.kind === 'number' ? 0.1 : 1}
        value={draft} disabled={disabled} aria-invalid={invalid}
        onChange={(e) => onChange(e.target.value)} className={`${inputClass} md:max-w-[12rem]`} />
    );
  }

  return (
    <div className="p-5 border-b border-line-soft last:border-b-0">
      <div className="flex items-center gap-2 mb-1 flex-wrap">
        <label htmlFor={s.kind === 'amounts' ? `${id}-${currenciesOf(s)[0]?.code}` : id} className="text-sm font-extrabold text-ink">{s.label}</label>
        {changed && <Badge tone="gold">Changed</Badge>}
      </div>
      {s.note && <div className="text-xs text-muted mb-3">{s.note}</div>}
      {!s.note && <div className="mb-2" />}
      {input}
      <div className="mt-2.5 flex flex-wrap items-center gap-x-4 gap-y-1.5 text-xs text-muted">
        <span><b className="font-bold text-body">Default: </b>{formatValue(s, s.default)}</span>
        <span><b className="font-bold text-body">Allowed: </b>{allowedText(s)}</span>
        {canReset && (
          <Button size="sm" variant="ghost" icon={RotateCcw} onClick={onUseDefault}>
            Use default
          </Button>
        )}
      </div>
      {serverNow && (
        <div className="mt-2 flex items-start gap-1.5 text-xs text-gold">
          <AlertTriangle size={14} aria-hidden="true" className="flex-shrink-0 mt-px" />
          <span className="min-w-0 break-words">On the server now: {serverNow}</span>
        </div>
      )}
      {error && (
        <div role="alert" className="mt-2 flex items-start gap-1.5 text-xs text-red">
          <AlertCircle size={14} aria-hidden="true" className="flex-shrink-0 mt-px" />
          <span className="min-w-0 break-words">{error}</span>
        </div>
      )}
    </div>
  );
};

export default TunableField;

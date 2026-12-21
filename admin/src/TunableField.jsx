import { useState } from 'react';
import { AlertCircle, AlertTriangle, RotateCcw } from 'lucide-react';
import { Badge, Button, SelectField, TextField } from './kit';
import { currenciesOf, allowedText, formatValue, timeOptions, fmtClock, groupDigits, unitSuffix } from './tunablesShared';

// An amount box shows its number with thousands separators ("150,000") until it is focused, then the plain text.
const AmountBox = ({ id, code, label, value, disabled, invalid, onChange, suffix }) => {
  const [focused, setFocused] = useState(false);
  return (
    <TextField id={id} label={code.toUpperCase()} aria-label={label} suffix={suffix} inputMode="decimal"
      value={focused ? value : groupDigits(value)} disabled={disabled} aria-invalid={invalid}
      onFocus={() => setFocused(true)} onBlur={() => setFocused(false)}
      onChange={(e) => onChange(e.target.value)} />
  );
};

/** One setting: label, note, "Default / Allowed" line on the left; the box (with its unit inside) and "Use default" on the right. */
const TunableField = ({ setting: s, draft, onChange, disabled, readOnly, error, serverNow, changed, canReset, onUseDefault, symbols }) => {
  const id = `tunable-${s.key}`;
  const invalid = !!error;

  let input;
  if (s.kind === 'amounts') {
    input = (
      <div className="grid grid-cols-[repeat(auto-fit,minmax(136px,1fr))] gap-3 flex-1 min-w-0">
        {currenciesOf(s).map(({ code: c }) => (
          <AmountBox key={c} id={`${id}-${c}`} code={c} label={`${s.label}, ${c.toUpperCase()}`} value={draft[c] ?? ''}
            disabled={disabled} invalid={invalid} suffix={unitSuffix(s, c, symbols)} onChange={(v) => onChange({ ...draft, [c]: v })} />
        ))}
      </div>
    );
  } else if (s.kind === 'time') {
    input = readOnly ? (
      <span className="text-sm font-semibold text-ink">{fmtClock(draft)}</span>
    ) : (
      <SelectField id={id} aria-label={s.label} value={draft} disabled={disabled} aria-invalid={invalid}
        onChange={(e) => onChange(e.target.value)} className="flex-1">
        {timeOptions(s).map((t) => <option key={t} value={t}>{fmtClock(t)}</option>)}
      </SelectField>
    );
  } else if (s.kind === 'day_list') {
    input = (
      <TextField id={id} aria-label={s.label} inputMode="numeric" placeholder="14, 7, 3, 1" value={draft} disabled={disabled}
        aria-invalid={invalid} onChange={(e) => onChange(e.target.value)} className="flex-1" />
    );
  } else {
    input = (
      <TextField id={id} aria-label={s.label} inputMode="decimal" value={draft} disabled={disabled} suffix={unitSuffix(s)}
        aria-invalid={invalid} onChange={(e) => onChange(e.target.value)} className="flex-1" />
    );
  }

  return (
    <div className="flex flex-wrap items-start gap-x-6 gap-y-3 p-5 border-b border-line-soft last:border-b-0">
      <div className="flex-[1_1_300px] min-w-0 flex flex-col gap-1">
        <div className="flex items-center gap-2 flex-wrap">
          <span className="text-sm font-bold text-ink">{s.label}</span>
          {changed && <Badge tone="gold">Changed</Badge>}
        </div>
        {s.note && <span className="text-[13px] leading-normal text-muted">{s.note}</span>}
        <span className="text-xs text-muted">
          Default: <b className="font-bold text-body">{formatValue(s, s.default, symbols)}</b> · Allowed: {allowedText(s, symbols)}
        </span>
      </div>
      <div className="flex-[1_1_300px] max-w-[440px] min-w-0 flex flex-col gap-2">
        <div className="flex flex-wrap items-end gap-2">
          {input}
          {canReset && (
            <Button size="sm" variant="ghost" icon={RotateCcw} onClick={onUseDefault} disabled={disabled}>
              Use default
            </Button>
          )}
        </div>
        {serverNow && (
          <div className="flex items-start gap-1.5 text-xs text-gold">
            <AlertTriangle size={14} aria-hidden="true" className="flex-shrink-0 mt-px" />
            <span className="min-w-0 break-words">On the server now: {serverNow}</span>
          </div>
        )}
        {error && (
          <div role="alert" className="flex items-start gap-1.5 text-xs text-red">
            <AlertCircle size={14} aria-hidden="true" className="flex-shrink-0 mt-px" />
            <span className="min-w-0 break-words">{error}</span>
          </div>
        )}
      </div>
    </div>
  );
};

export default TunableField;

import { useMemo } from 'react';
import { ErrorState, SelectField, Skeleton } from './kit';
import { monthOptions, monthText } from './moneyFormat';

/** A month picker: a select of recent months (a month input is not supported everywhere). `min` hides earlier months. */
export const MonthSelect = ({ id, value, onChange, min, back = 24, forward = 1, label, className, disabled }) => {
  const options = useMemo(() => {
    const list = monthOptions(back, forward).filter((m) => !min || m >= min);
    return list.includes(value) || !value ? list : [...list, value];
  }, [back, forward, min, value]);
  return (
    <SelectField id={id} label={label} value={value} onChange={(e) => onChange(e.target.value)} className={className} disabled={disabled}>
      {options.map((m) => <option key={m} value={m}>{monthText(m)}</option>)}
    </SelectField>
  );
};

/** A failed load, with Retry. */
export const LoadError = ({ message, onRetry }) => <ErrorState title={message} onRetry={onRetry || undefined} />;

/** The loading look: a few grey rows. */
export const Spinner = () => (
  <div aria-busy="true" aria-label="Loading" className="flex flex-col gap-3">
    <Skeleton className="h-4 w-2/5" />
    <Skeleton className="h-4 w-4/5" />
    <Skeleton className="h-4 w-3/5" />
  </div>
);

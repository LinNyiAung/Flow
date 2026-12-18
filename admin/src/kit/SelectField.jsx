import { useId } from 'react';
import { ChevronDown } from 'lucide-react';
import { cx } from './cx';
import { errorClass, hintClass, labelClass, selectClass } from './fieldStyles';

/** A labelled drop-down. Put <option>s in `children`. `hint` / `error` work as in TextField. */
export const SelectField = ({ id, label, hint, error, className, children, ...selectProps }) => {
  const auto = useId();
  const fieldId = id || auto;
  const noteId = `${fieldId}-note`;
  const note = error || hint;
  return (
    <div className={cx('flex flex-col gap-1.5 w-full min-w-0', className)}>
      {label && <label htmlFor={fieldId} className={labelClass}>{label}</label>}
      <div className="relative">
        <select
          id={fieldId}
          aria-invalid={error ? 'true' : undefined}
          aria-describedby={note ? noteId : undefined}
          className={selectClass}
          {...selectProps}
        >
          {children}
        </select>
        <ChevronDown size={16} aria-hidden="true" className="pointer-events-none absolute right-3 top-1/2 -translate-y-1/2 text-muted" />
      </div>
      {note && <span id={noteId} role={error ? 'alert' : undefined} className={error ? errorClass : hintClass}>{note}</span>}
    </div>
  );
};

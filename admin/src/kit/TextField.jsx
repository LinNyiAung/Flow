import { useId } from 'react';
import { cx } from './cx';
import { errorClass, hintClass, inputClass, labelClass } from './fieldStyles';

/**
 * A labelled text box. `hint` is help text; `error` replaces it in red and marks the box invalid. `suffix` draws a
 * unit ("days", "Ks", "USD", "x") inside the box at the right; it is part of the box, not of the value.
 */
export const TextField = ({ id, label, hint, error, suffix, className, ...inputProps }) => {
  const auto = useId();
  const fieldId = id || auto;
  const noteId = `${fieldId}-note`;
  const note = error || hint;
  const input = (
    <input
      id={fieldId}
      type="text"
      aria-invalid={error ? 'true' : undefined}
      aria-describedby={note ? noteId : undefined}
      {...inputProps}
      className={cx(inputClass, suffix && '!pr-14', inputProps.className)}
    />
  );
  return (
    <div className={cx('flex flex-col gap-1.5 w-full min-w-0', className)}>
      {label && <label htmlFor={fieldId} className={labelClass}>{label}</label>}
      {suffix ? (
        <div className="relative w-full min-w-0">
          {input}
          <span aria-hidden="true" className="absolute right-3.5 top-1/2 -translate-y-1/2 text-[13px] font-semibold text-muted pointer-events-none select-none">
            {suffix}
          </span>
        </div>
      ) : input}
      {note && <span id={noteId} role={error ? 'alert' : undefined} className={error ? errorClass : hintClass}>{note}</span>}
    </div>
  );
};

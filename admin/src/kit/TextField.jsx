import { useId } from 'react';
import { cx } from './cx';
import { errorClass, hintClass, inputClass, labelClass } from './fieldStyles';

/** A labelled text box. `hint` is help text; `error` replaces it in red and marks the box invalid. */
export const TextField = ({ id, label, hint, error, className, ...inputProps }) => {
  const auto = useId();
  const fieldId = id || auto;
  const noteId = `${fieldId}-note`;
  const note = error || hint;
  return (
    <div className={cx('flex flex-col gap-1.5 w-full min-w-0', className)}>
      {label && <label htmlFor={fieldId} className={labelClass}>{label}</label>}
      <input
        id={fieldId}
        type="text"
        aria-invalid={error ? 'true' : undefined}
        aria-describedby={note ? noteId : undefined}
        className={inputClass}
        {...inputProps}
      />
      {note && <span id={noteId} role={error ? 'alert' : undefined} className={error ? errorClass : hintClass}>{note}</span>}
    </div>
  );
};

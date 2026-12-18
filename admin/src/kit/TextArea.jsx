import { useId } from 'react';
import { cx } from './cx';
import { errorClass, hintClass, labelClass, textAreaClass } from './fieldStyles';

/** A labelled multi-line box. `hint` / `error` work as in TextField. */
export const TextArea = ({ id, label, hint, error, className, ...textAreaProps }) => {
  const auto = useId();
  const fieldId = id || auto;
  const noteId = `${fieldId}-note`;
  const note = error || hint;
  return (
    <div className={cx('flex flex-col gap-1.5 w-full min-w-0', className)}>
      {label && <label htmlFor={fieldId} className={labelClass}>{label}</label>}
      <textarea
        id={fieldId}
        aria-invalid={error ? 'true' : undefined}
        aria-describedby={note ? noteId : undefined}
        className={textAreaClass}
        {...textAreaProps}
      />
      {note && <span id={noteId} role={error ? 'alert' : undefined} className={error ? errorClass : hintClass}>{note}</span>}
    </div>
  );
};

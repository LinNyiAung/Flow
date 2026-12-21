import { cx } from './cx';

/** An on/off switch. `label` names it for screen readers; `onChange(next)` gets the new value. */
export const Switch = ({ checked, onChange, label, disabled, title }) => (
  <button
    title={title}
    type="button"
    role="switch"
    aria-checked={checked}
    aria-label={label}
    disabled={disabled}
    onClick={() => onChange(!checked)}
    className={cx(
      'relative w-10 h-6 rounded-full flex-shrink-0 border-0 p-0 cursor-pointer transition-colors',
      'focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-jade',
      'disabled:opacity-60 disabled:cursor-not-allowed',
      checked ? 'bg-jade-fill' : 'bg-outline',
    )}
  >
    <span className={cx('absolute top-0.5 left-0.5 w-5 h-5 rounded-full bg-on-jade shadow-sm transition-transform', checked && 'translate-x-4')} />
  </button>
);

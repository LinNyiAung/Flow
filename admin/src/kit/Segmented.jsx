import { cx } from './cx';

/**
 * A row of choices where one is on. `options` is [{ value, label, count? }]; `label` names the group for screen
 * readers. Each button is a toggle (aria-pressed); `onChange(value)` runs when another one is picked.
 */
export const Segmented = ({ options, value, onChange, label, className }) => (
  <div
    role="group"
    aria-label={label}
    className={cx('inline-flex gap-0.5 p-[3px] rounded-[11px] bg-track max-w-full box-border overflow-x-auto', className)}
  >
    {options.map((o) => {
      const on = o.value === value;
      return (
        <button
          key={o.value}
          type="button"
          aria-pressed={on}
          onClick={() => onChange(o.value)}
          className={cx(
            'h-8 px-3.5 border-0 rounded-lg text-[13px] font-bold whitespace-nowrap cursor-pointer transition-colors',
            'focus-visible:outline focus-visible:outline-2 focus-visible:outline-jade',
            on ? 'bg-card text-ink shadow-[0_1px_2px_rgba(16,24,21,0.12)]' : 'bg-transparent text-muted hover:text-ink',
          )}
        >
          {o.label}
          {o.count != null && <span className="ml-1.5 font-semibold tabular-nums opacity-70">{o.count}</span>}
        </button>
      );
    })}
  </div>
);

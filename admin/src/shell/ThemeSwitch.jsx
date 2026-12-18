import { Monitor, Moon, Sun } from 'lucide-react';
import { cx } from '../kit';

const OPTIONS = [
  { value: 'light', label: 'Light', icon: Sun },
  { value: 'dark', label: 'Dark', icon: Moon },
  { value: 'system', label: 'Match device', icon: Monitor },
];

/**
 * Light / Dark / Match device. `choice` and `onChange` come from the one useTheme() in App, so every copy of this
 * switch (sidebar, phone menu) stays in step. `compact` shows the icons only (the sidebar is narrow); the names stay
 * as the buttons' accessible names.
 */
export const ThemeSwitch = ({ choice, onChange, compact = false }) => (
  <div role="group" aria-label="Colour theme" className="flex gap-0.5 p-[3px] rounded-[11px] bg-track box-border max-w-full">
    {OPTIONS.map(({ value, label, icon }) => {
      const on = choice === value;
      const Icon = icon;
      return (
        <button
          key={value}
          type="button"
          aria-pressed={on}
          aria-label={compact ? label : undefined}
          title={label}
          onClick={() => onChange(value)}
          className={cx(
            'h-8 min-w-0 flex items-center justify-center gap-1.5 rounded-lg text-[13px] font-bold whitespace-nowrap transition-colors',
            'focus-visible:outline focus-visible:outline-2 focus-visible:outline-jade',
            compact ? 'flex-1 px-2' : 'flex-auto px-3',
            on ? 'bg-card text-ink shadow-[0_1px_2px_rgba(16,24,21,0.12)]' : 'bg-transparent text-muted hover:text-ink',
          )}
        >
          <Icon size={15} aria-hidden="true" className="flex-shrink-0" />
          {!compact && <span>{label}</span>}
        </button>
      );
    })}
  </div>
);

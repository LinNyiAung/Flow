import { cx } from './cx';
import { Spinner } from './Spinner';

const VARIANT = {
  primary: 'bg-jade-fill border-jade-fill text-on-jade hover:brightness-110',
  secondary: 'bg-card border-outline text-ink hover:bg-hover',
  ghost: 'bg-transparent border-transparent text-jade hover:bg-jade-container',
  danger: 'bg-red-fill border-red-fill text-white hover:brightness-110',
};

const SIZE = {
  md: 'h-10 px-[18px] text-sm',
  sm: 'h-8 px-3 text-[13px]',
};

/**
 * A pill button. `icon` is an icon component (e.g. from lucide-react) shown before the label. `busy` shows a spinner,
 * disables the button and sets aria-busy. Any other prop (onClick, disabled, type, ...) goes to the <button>.
 */
export const Button = ({ variant = 'secondary', size = 'md', icon: Icon, busy = false, disabled, className, children, type = 'button', ...buttonProps }) => (
  <button
    type={type}
    disabled={disabled || busy}
    aria-busy={busy ? 'true' : undefined}
    className={cx(
      'inline-flex items-center justify-center gap-2 box-border rounded-full border font-semibold whitespace-nowrap transition-colors',
      'focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-jade',
      'disabled:opacity-60 disabled:cursor-not-allowed',
      VARIANT[variant] || VARIANT.secondary,
      SIZE[size] || SIZE.md,
      className,
    )}
    {...buttonProps}
  >
    {busy ? <Spinner /> : Icon ? <Icon size={16} aria-hidden="true" className="flex-shrink-0" /> : null}
    {children}
  </button>
);

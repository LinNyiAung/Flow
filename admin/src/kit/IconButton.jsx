import { cx } from './cx';

const SIZE = {
  md: 'h-10 w-10',
  sm: 'h-8 w-8',
};

/** A round icon-only button. `label` is its accessible name (aria-label); `icon` is an icon component. */
export const IconButton = ({ label, icon: Icon, size = 'md', className, type = 'button', ...buttonProps }) => (
  <button
    type={type}
    aria-label={label}
    title={label}
    className={cx(
      'inline-flex items-center justify-center flex-shrink-0 box-border rounded-full border border-outline bg-card text-ink transition-colors hover:bg-hover',
      'focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-jade',
      'disabled:opacity-60 disabled:cursor-not-allowed',
      SIZE[size] || SIZE.md,
      className,
    )}
    {...buttonProps}
  >
    {Icon && <Icon size={size === 'sm' ? 14 : 16} aria-hidden="true" />}
  </button>
);

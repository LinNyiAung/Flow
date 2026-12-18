import { cx } from './cx';

const TONE = {
  jade: 'bg-jade-container text-jade',
  gold: 'bg-gold-container text-gold',
  blue: 'bg-blue-container text-blue',
  red: 'bg-red-container text-red',
  grey: 'bg-line-soft text-body',
};

/** A 22 px label in a tone pair. */
export const Badge = ({ tone = 'grey', className, children }) => (
  <span
    className={cx(
      'inline-flex items-center gap-1.5 h-[22px] px-2 rounded-lg text-xs font-bold whitespace-nowrap',
      TONE[tone] || TONE.grey,
      className,
    )}
  >
    {children}
  </span>
);

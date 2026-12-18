import { cx } from './cx';

/**
 * A white card: 16 px radius, 1 px border. `title` (and `actions` beside it) make a header. With `padded={false}` the
 * body has no padding, for a table that runs edge to edge (the header keeps its own).
 */
export const Card = ({ title, actions, padded = true, className, children, ...sectionProps }) => (
  <section
    className={cx(
      'bg-card border border-line rounded-2xl shadow-card flex flex-col min-w-0 box-border',
      padded ? 'p-5 gap-4' : 'overflow-hidden',
      className,
    )}
    {...sectionProps}
  >
    {(title || actions) && (
      <div className={cx('flex flex-wrap items-center justify-between gap-3', !padded && 'px-5 pt-5 pb-4')}>
        {title && <h2 className="m-0 min-w-0 text-[15px] font-extrabold text-ink break-words">{title}</h2>}
        {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
      </div>
    )}
    {children}
  </section>
);

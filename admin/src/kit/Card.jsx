import { cx } from './cx';

/**
 * A white card: 16 px radius, 1 px border. `title` (16 px bold) with an optional 13 px muted `subtitle` right under
 * it, and `actions` at the right, make the header. With `padded={false}` the body has no padding, for a table that
 * runs edge to edge (the header keeps its own).
 */
export const Card = ({ title, subtitle, actions, padded = true, className, children, ...sectionProps }) => (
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
        {title && (
          <div className="flex flex-col gap-0.5 min-w-0">
            <h2 className="m-0 min-w-0 text-base font-bold text-ink break-words">{title}</h2>
            {subtitle && <p className="m-0 text-[13px] leading-normal text-muted break-words">{subtitle}</p>}
          </div>
        )}
        {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
      </div>
    )}
    {children}
  </section>
);

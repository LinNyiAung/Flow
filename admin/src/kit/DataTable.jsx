import { cx } from './cx';

/**
 * A table in the design's look, inside a box that scrolls sideways so a wide table never widens the page. Give the
 * <thead>/<tbody> as `children`; `minWidth` (px) is how narrow the table may get before the box starts to scroll.
 * Other props (aria-label, ...) go to the <table>.
 */
export const DataTable = ({ minWidth, className, children, ...tableProps }) => (
  <div className="overflow-x-auto min-w-0 max-w-full">
    <table className={cx('data-table', className)} style={minWidth ? { minWidth } : undefined} {...tableProps}>
      {children}
    </table>
  </div>
);

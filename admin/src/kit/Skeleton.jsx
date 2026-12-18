import { cx } from './cx';

/** A grey shape standing in for data that is loading. Size it with `className` (e.g. "h-3 w-1/2"). Put aria-busy on the wrapper. */
export const Skeleton = ({ className }) => (
  <span aria-hidden="true" className={cx('block rounded-md bg-track animate-pulse', className)} />
);

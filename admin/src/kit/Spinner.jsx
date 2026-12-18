import { Loader2 } from 'lucide-react';
import { cx } from './cx';

// A small turning ring. Decorative: whatever shows it says what is loading (Button sets aria-busy).
export const Spinner = ({ size = 16, className }) => (
  <Loader2 size={size} aria-hidden="true" className={cx('animate-spin flex-shrink-0', className)} />
);

import { RefreshCw } from 'lucide-react';
import { IconButton } from './IconButton';
import { cx } from './cx';

/**
 * The round Reload icon at the right of a page header (put it in PageHeader's `actions`). The arrows spin while
 * `loading`; the button stays pressable, like the other pages' Reload.
 */
export const ReloadButton = ({ onClick, loading = false, label = 'Reload', className, ...rest }) => (
  <IconButton
    label={label}
    icon={RefreshCw}
    onClick={onClick}
    className={cx(loading && '[&>svg]:animate-spin', className)}
    {...rest}
  />
);

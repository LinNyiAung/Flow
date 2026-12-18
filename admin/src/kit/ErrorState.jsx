import { AlertTriangle, RefreshCw } from 'lucide-react';
import { Button } from './Button';

/** A red banner for a load that failed. With `onRetry` it shows a Retry button. */
export const ErrorState = ({ title = 'Couldn’t load this', text, onRetry }) => (
  <div role="alert" className="flex flex-wrap items-center gap-3 px-4 py-3.5 rounded-[14px] bg-red-container text-red-deep">
    <AlertTriangle size={20} aria-hidden="true" className="flex-shrink-0 text-red" />
    <div className="flex-1 basis-[280px] min-w-0 flex flex-col gap-0.5">
      <b className="text-sm break-words">{title}</b>
      {text && <span className="text-[13px] break-words">{text}</span>}
    </div>
    {onRetry && <Button size="sm" icon={RefreshCw} onClick={onRetry}>Retry</Button>}
  </div>
);

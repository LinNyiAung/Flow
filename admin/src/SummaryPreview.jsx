import { useEffect, useState } from 'react';
import { errorMessage, getSummaryPreview } from './api';
import { Button, ErrorState, Modal, Skeleton } from './kit';

/**
 * "See an example": today's daily summary as the server would send it with the saved settings. Reading it sends
 * nothing and uses up nothing, so the real summary still goes out as usual. It shows the saved settings, not any
 * edits that are not saved yet.
 */
const SummaryPreview = ({ token, onClose }) => {
  const [tries, setTries] = useState(0);
  const [state, setState] = useState({ key: null, data: null, error: null });
  const loading = state.key !== tries;

  useEffect(() => {
    const ctl = new AbortController();
    getSummaryPreview(token, ctl.signal)
      .then((data) => setState({ key: tries, data, error: null }))
      .catch((err) => {
        if (ctl.signal.aborted) return;
        console.error(err);
        setState({ key: tries, data: null, error: errorMessage(err, 'Could not load the example') });
      });
    return () => ctl.abort();
  }, [token, tries]);

  const { data, error } = state;

  return (
    <Modal
      title="Example of the daily summary"
      size="md"
      onClose={onClose}
      footer={<Button onClick={onClose}>Close</Button>}
    >
      <p className="m-0 text-[13px] text-muted">
        This is today&apos;s summary as it would be sent with the settings you have saved. Nothing is sent now.
      </p>
      {loading ? (
        <div aria-busy="true" aria-label="Loading the example" className="flex flex-col gap-2">
          <Skeleton className="h-4 w-2/3" />
          <Skeleton className="h-40 w-full" />
        </div>
      ) : error ? (
        <ErrorState title={error} onRetry={() => setTries((n) => n + 1)} />
      ) : (
        <>
          {data?.subject && <b className="text-sm text-ink break-words">{data.subject}</b>}
          <pre className="m-0 p-4 rounded-xl bg-page border border-line-soft text-[13px] leading-relaxed text-ink font-sans whitespace-pre-wrap break-words">
            {data?.text || 'The summary has nothing in it.'}
          </pre>
        </>
      )}
    </Modal>
  );
};

export default SummaryPreview;

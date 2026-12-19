import { useCallback, useEffect, useRef, useState } from 'react';
import { ApiError } from './api';
import { actionErrorMessage } from './refusals';
import { useNotify } from './ui';
import { fmtWhen } from './yangonTime';

/**
 * Runs one action on a person's page (unlock, release, refresh, add a note ...): the page shows which one is running
 * (`busy` is its key), a success notice or the refusal in plain English, and the person is re-read afterwards. A
 * refusal that says the state moved on (409) re-reads the person too, so the buttons show what is true now.
 * `run(key, action, success)` resolves to true when the action worked; `success` is a text or a function of the result.
 */
export default function usePersonAction(onRefresh) {
  const notify = useNotify();
  const [busy, setBusy] = useState(null);
  const alive = useRef(true);
  useEffect(() => { alive.current = true; return () => { alive.current = false; }; }, []);

  const run = useCallback(async (key, action, success) => {
    setBusy(key);
    let ok = false;
    let reread = false;
    try {
      const result = await action();
      notify('success', typeof success === 'function' ? success(result) : success);
      ok = true;
      reread = true;
    } catch (err) {
      notify('error', actionErrorMessage(err, 'Something went wrong', fmtWhen));
      reread = err instanceof ApiError && err.status === 409;
    }
    if (reread && onRefresh) {
      try {
        await onRefresh();
      } catch {
        notify('error', ok
          ? 'Done, but the details could not be refreshed. Go back to the list and open this person again.'
          : 'The details could not be refreshed. Go back to the list and open this person again.');
      }
    }
    if (alive.current) setBusy(null);
    return ok;
  }, [notify, onRefresh]);

  return { busy, run };
}

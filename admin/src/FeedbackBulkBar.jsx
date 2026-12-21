import { useRef, useState } from 'react';
import { CheckCircle2, Clock, UserPlus } from 'lucide-react';
import { bulkFeedback, errorMessage } from './api';
import { Button, Modal, SelectField, cx } from './kit';
import { groupFailures } from './people';
import { actionErrorMessage, refusalText } from './refusals';
import { useNotify } from './ui';
import { bulkResultText, bulkSummary } from './feedbackShared';

// Who could not be changed, and why: shown when some of the ticked feedback were skipped.
function SkippedDialog({ result, names, onClose }) {
  const groups = groupFailures(result.failed, names, refusalText);
  return (
    <Modal title="Some could not be changed" size="sm" onClose={onClose} footer={<Button variant="primary" onClick={onClose}>Close</Button>}>
      <div className="flex flex-col gap-3" role="status">
        <p className="m-0 font-semibold text-ink">{bulkResultText(result.done, result.failed)}</p>
        {groups.map((group) => (
          <div key={group.reason} className="flex flex-col gap-1 p-3 rounded-xl bg-gold-container text-gold">
            <span className="text-sm font-bold break-words">{group.text}</span>
            <span className="text-[13px] break-words">{group.people.join(', ')}</span>
          </div>
        ))}
        <p className="m-0 text-[13px] text-muted">The ones that worked are no longer ticked. The skipped ones still are.</p>
      </div>
    </Modal>
  );
}

function AssignDialog({ count, assignees, adminId, busy, error, onClose, onAssign }) {
  const [choice, setChoice] = useState('');
  return (
    <Modal
      title={`Assign ${count === 1 ? '1 feedback' : `${count} feedback`}`} size="sm" onClose={busy ? () => {} : onClose} closeOnBackdrop={false}
      footer={(
        <>
          <Button onClick={onClose} disabled={busy}>Cancel</Button>
          <Button variant="primary" busy={busy} disabled={busy || !choice} onClick={() => onAssign(choice === '__none' ? null : choice)}>Assign</Button>
        </>
      )}
    >
      <SelectField id="feedback-bulk-assign" label="Assign to" value={choice} onChange={(e) => setChoice(e.target.value)} disabled={busy}>
        <option value="" disabled>Pick an admin</option>
        {assignees.map((a) => <option key={a.id} value={a.id}>{a.name}{a.id === adminId ? ' (you)' : ''}</option>)}
        <option value="__none">No one (unassign)</option>
      </SelectField>
      {error && <div role="alert" className="text-xs text-red break-words">{error}</div>}
    </Modal>
  );
}

/**
 * The bar over the feedback list while rows are ticked: "N selected", Assign to..., Mark resolved, Waiting on user,
 * Clear. Write roles only. `ids` are the ticked rows on screen, `names` maps an id to the sender's name,
 * `onFinished({ done, failed })` runs after every request so the page can untick the ones that worked and reload.
 * A request in flight turns the buttons off, so nothing is sent twice.
 */
const FeedbackBulkBar = ({ token, ids, names, assignees, adminId, onClear, onFinished }) => {
  const notify = useNotify();
  const [busy, setBusy] = useState(false);
  const [dialog, setDialog] = useState(null);   // 'assign'
  const [assignError, setAssignError] = useState('');
  const [skipped, setSkipped] = useState(null);
  const running = useRef(false);

  // Returns true when the request was answered (the assign pop-up then closes).
  const run = async (body, failText) => {
    if (running.current) return false;
    running.current = true;
    setBusy(true);
    try {
      const res = await bulkFeedback(token, { ids, ...body });
      const done = res?.done ?? [];
      const failed = res?.failed ?? [];
      notify(done.length === 0 ? 'error' : 'success', bulkResultText(done, failed));
      onFinished({ done, failed });
      if (failed.length > 0) setSkipped({ done, failed });
      return true;
    } catch (err) {
      const text = actionErrorMessage(err, errorMessage(err, failText));
      if (body.action === 'assign') setAssignError(text); else notify('error', text);
      return false;
    } finally {
      running.current = false;
      setBusy(false);
    }
  };

  const assign = async (adminToAssign) => {
    setAssignError('');
    if (await run({ action: 'assign', admin_id: adminToAssign }, 'Failed to assign the ticked feedback')) setDialog(null);
  };

  return (
    <>
      <div
        role="toolbar"
        aria-label="Bulk actions"
        className={cx(
          'fixed z-30 left-3 right-3 bottom-3 rounded-2xl border border-line shadow-[0_10px_30px_rgba(16,24,21,0.25)]',
          'md:static md:z-auto md:rounded-none md:border-0 md:border-b md:shadow-none',
          'flex flex-wrap items-center gap-2 px-4 py-2.5 bg-jade-container',
        )}
      >
        <b className="text-sm text-jade-deep">{bulkSummary(ids.length)}</b>
        <span className="flex-1" />
        <Button size="sm" icon={UserPlus} disabled={busy} onClick={() => { setAssignError(''); setDialog('assign'); }}>Assign to{'\u2026'}</Button>
        <Button size="sm" icon={CheckCircle2} disabled={busy} onClick={() => run({ action: 'status', status: 'resolved' }, 'Failed to mark the ticked feedback resolved')}>Mark resolved</Button>
        <Button size="sm" icon={Clock} disabled={busy} onClick={() => run({ action: 'status', status: 'waiting' }, 'Failed to change the ticked feedback')}>Waiting on user</Button>
        <button
          type="button"
          onClick={onClear}
          disabled={busy}
          className="h-8 px-2 border-0 bg-transparent text-jade text-[13px] font-bold cursor-pointer rounded focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-jade"
        >
          Clear
        </button>
      </div>
      {dialog === 'assign' && (
        <AssignDialog count={ids.length} assignees={assignees} adminId={adminId} busy={busy} error={assignError} onClose={() => setDialog(null)} onAssign={assign} />
      )}
      {skipped && <SkippedDialog result={skipped} names={names} onClose={() => setSkipped(null)} />}
    </>
  );
};

export default FeedbackBulkBar;

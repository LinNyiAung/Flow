import { useRef, useState } from 'react';
import { Badge, Button, Modal, Segmented, TextArea } from './kit';
import { replyFeedback, errorMessage } from './api';
import { actionErrorMessage } from './refusals';
import { useNotify } from './ui';
import { useDiscardClose } from './useDiscardClose';
import { fmtWhen } from './yangonTime';
import { AFTER_OPTIONS, REPLY_MAX, categoryLabel, replyCounter, replyIntro, replyProblem } from './feedbackShared';

/**
 * Answers one feedback in the person's app inbox (and as a push). The feedback is shown first, then the reply box, the
 * status it gets afterwards, and Send. Send is off while the request is on its way, so a reply can't go twice.
 *
 * `onSent({ devices, status })` runs after the reply went out; the page then updates the row. `onClose()` closes.
 */
export const FeedbackReplyDialog = ({ token, item, onClose, onSent }) => {
  const notify = useNotify();
  const [message, setMessage] = useState('');
  const [then, setThen] = useState('reviewed');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const sending = useRef(false);
  const requestClose = useDiscardClose(message.trim() !== '', onClose, 'You have typed a reply and nothing has been sent yet.');
  const problem = replyProblem(message);
  const who = item.user_name || item.user_email || 'Unknown';

  const send = async () => {
    if (sending.current || problem) return;
    sending.current = true;
    setBusy(true);
    setError('');
    try {
      const res = await replyFeedback(token, item.id, { message: message.trim(), then });
      notify('success', `Reply sent to ${who}.`);
      onSent(res);
      onClose();
    } catch (err) {
      setError(actionErrorMessage(err, errorMessage(err, 'Failed to send the reply')));
      sending.current = false;
      setBusy(false);
    }
  };

  return (
    <Modal
      title={`Reply to ${who}`}
      size="md"
      onClose={busy ? () => {} : requestClose}
      closeOnBackdrop={false}
      footer={(
        <>
          <Button onClick={requestClose} disabled={busy}>Cancel</Button>
          <Button variant="primary" onClick={send} busy={busy} disabled={busy || !!problem}>Send reply</Button>
        </>
      )}
    >
      <div className="flex flex-col gap-1.5 p-3.5 rounded-xl bg-page border border-line-soft min-w-0">
        <div className="flex flex-wrap items-center gap-2 text-xs text-muted">
          <Badge tone="grey">{categoryLabel(item.category)}</Badge>
          <span className="font-bold text-ink break-words">{who}</span>
          <span>{fmtWhen(item.created_at)}</span>
        </div>
        <div className="text-sm text-body leading-normal whitespace-pre-wrap break-words">{item.message}</div>
      </div>
      <TextArea
        label="Your reply" value={message} rows={4} autoFocus disabled={busy}
        onChange={(e) => setMessage(e.target.value)}
        error={message.trim().length > REPLY_MAX ? problem : undefined}
        hint={replyCounter(message)}
      />
      <div className="flex flex-col gap-1.5">
        <span className="text-xs font-bold text-body">After sending</span>
        <Segmented label="After sending" options={AFTER_OPTIONS} value={then} onChange={setThen} />
      </div>
      <p className="m-0 text-[13px] text-muted leading-normal">{replyIntro(then)}</p>
      {error && <div role="alert" className="text-xs text-red break-words">{error}</div>}
    </Modal>
  );
};

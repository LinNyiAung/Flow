import { useState } from 'react';
import { errorMessage } from './api';
import { Button, Modal } from './kit';

// A pop-up with a form in it. `onConfirm` runs the action; when it throws, the message shows in the pop-up and
// what was typed stays, so the admin can fix it or try again. On success the owner closes the pop-up.
export default function ActionModal({ title, confirmLabel, tone = 'primary', icon, canConfirm = true, errorText = 'Something went wrong', onConfirm, onClose, children }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  const submit = async () => {
    setBusy(true);
    setError('');
    try {
      await onConfirm();
    } catch (err) {
      setError(errorMessage(err, errorText));
      setBusy(false);
    }
  };

  return (
    <Modal
      title={title}
      onClose={busy ? () => {} : onClose}
      closeOnBackdrop={false}
      footer={(
        <>
          <Button onClick={onClose} disabled={busy}>Cancel</Button>
          <Button variant={tone} icon={icon} onClick={submit} busy={busy} disabled={!canConfirm}>{confirmLabel}</Button>
        </>
      )}
    >
      {children}
      {error && <div role="alert" className="text-xs text-red break-words">{error}</div>}
    </Modal>
  );
}

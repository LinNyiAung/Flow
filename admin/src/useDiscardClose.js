import { useCallback } from 'react';
import { useConfirm } from './ui';

/**
 * For a pop-up with a form: returns `requestClose`, which closes at once when nothing was edited and otherwise asks
 * "Discard your changes?" first. `message` says what would be lost.
 */
export function useDiscardClose(dirty, onClose, message = 'You have unsaved changes.') {
  const askConfirm = useConfirm();
  return useCallback(async () => {
    if (!dirty) { onClose(); return; }
    const ok = await askConfirm({
      title: 'Discard your changes?',
      message,
      confirmLabel: 'Discard',
      cancelLabel: 'Keep editing',
      tone: 'danger',
    });
    if (ok) onClose();
  }, [dirty, onClose, askConfirm, message]);
}

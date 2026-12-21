import { useState } from 'react';
import { User, UserCheck, UserMinus, Users } from 'lucide-react';
import { useNotify } from './ui';
import { ActionMenu, Button, Modal, SelectField, cx } from './kit';
import { errorMessage } from './api';
import { actionErrorMessage } from './refusals';
import { assignMenu, assigneeText, firstName, initials, isMine } from './assignShared';

/**
 * Who has a request: a round avatar with their letters, and their name or "Not assigned". People who can write also get
 * a small menu: "Assign to me", "Assign to...", "Unassign". Moderators only see the label.
 *
 * `onAssign(item, adminId | null)` does the work (and rejects on a refusal, which is shown here in plain English).
 * `assignees` is [{ id, name, role }] from the server, loaded by the page.
 */
export const AssigneeChip = ({ item, adminId, assignees = [], writable, onAssign, noun = 'request' }) => {
  const notify = useNotify();
  const [picking, setPicking] = useState(false);
  const [busy, setBusy] = useState(false);
  const assigned = item.assigned_to;
  const mine = isMine(item, adminId);

  // A moderator can't assign, so an unassigned row has nothing to say to them.
  if (!writable && !assigned) return null;

  const run = async (id) => {
    setBusy(true);
    try {
      await onAssign(item, id);
      return true;
    } catch (err) {
      notify('error', actionErrorMessage(err, errorMessage(err, `Failed to assign the ${noun}`)));
      return false;
    } finally {
      setBusy(false);
    }
  };

  const menuItems = writable ? assignMenu(item, adminId).map((choice) => {
    if (choice === 'me') return { key: 'me', label: 'Assign to me', icon: UserCheck, onSelect: () => run(adminId) };
    if (choice === 'pick') return { key: 'pick', label: 'Assign to\u2026', icon: Users, onSelect: () => setPicking(true) };
    return { key: 'none', label: 'Unassign', icon: UserMinus, onSelect: () => run(null) };
  }) : [];

  return (
    <div className="inline-flex items-center gap-2 min-w-0" data-assignee-chip>
      <span
        aria-hidden="true"
        className={cx(
          'flex-shrink-0 w-6 h-6 rounded-full inline-flex items-center justify-center text-[10px] font-extrabold',
          assigned ? 'bg-blue-container text-blue' : 'bg-page text-muted border border-line',
        )}
      >
        {assigned ? initials(assigned.name) : <User size={12} />}
      </span>
      <span className={cx('text-[13px] min-w-0 break-words', assigned ? 'font-semibold text-ink' : 'text-muted')}>
        {assigneeText(assigned)}{mine ? ' (you)' : ''}
      </span>
      {menuItems.length > 0 && (
        <ActionMenu label={`Assign ${item.name || `this ${noun}`}`} items={menuItems} className={busy ? 'opacity-60 pointer-events-none' : undefined} />
      )}
      {picking && (
        <PickDialog
          assignees={assignees} current={assigned?.id ?? ''} adminId={adminId} item={item} noun={noun}
          onClose={() => setPicking(false)}
          onPick={async (id) => { if (await run(id)) setPicking(false); }}
          busy={busy}
        />
      )}
    </div>
  );
};

export function PickDialog({ assignees, current, adminId, item, busy, onClose, onPick, noun = 'request' }) {
  const [choice, setChoice] = useState(current);
  return (
    <Modal
      size="sm" title={firstName(item.name) ? `Assign ${firstName(item.name)}'s ${noun}` : `Assign this ${noun}`} onClose={busy ? () => {} : onClose} closeOnBackdrop={false}
      footer={(
        <>
          <Button variant="ghost" onClick={onClose} disabled={busy}>Cancel</Button>
          <Button variant="primary" busy={busy} disabled={busy || !choice || choice === current} onClick={() => onPick(choice)}>Assign</Button>
        </>
      )}
    >
      <SelectField id={`assign-to-${item.id}`} label="Assign to" value={choice} onChange={(e) => setChoice(e.target.value)} disabled={busy}>
        <option value="" disabled>Pick an admin</option>
        {assignees.map((a) => (
          <option key={a.id} value={a.id}>{a.name}{a.id === adminId ? ' (you)' : ''}</option>
        ))}
      </SelectField>
    </Modal>
  );
}

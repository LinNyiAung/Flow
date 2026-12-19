import { useCallback, useEffect, useState } from 'react';
import { Pencil, Trash2 } from 'lucide-react';
import { addNote, deleteNote, editNote, errorMessage, getNotes } from './api';
import { Button, Card, ErrorState, ReloadButton, Skeleton, TextArea } from './kit';
import { personInitials } from './people';
import { actionErrorMessage } from './refusals';
import { useConfirm, useNotify } from './ui';
import { fmtDay, fmtWhen } from './yangonTime';

const NOTE_MAX = 2000;

const counter = (text) => `${text.length} of ${NOTE_MAX} characters`;

// One note: who and when, the text, and Edit / Delete where this admin may use them.
const NoteItem = ({ note, canEdit, canDelete, busy, onEdit, onDelete }) => {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(note.body);
  const who = note.admin_name || note.admin_email || 'A removed admin';
  const changed = draft.trim() !== note.body && draft.trim().length > 0;

  const save = async () => {
    if (await onEdit(note, draft.trim())) setEditing(false);
  };

  return (
    <li className="flex gap-3 py-3 border-b border-line-soft last:border-b-0 min-w-0">
      <span aria-hidden="true" className="flex-shrink-0 w-8 h-8 rounded-full bg-jade-container text-jade inline-flex items-center justify-center text-xs font-extrabold">
        {personInitials(note.admin_name, note.admin_email)}
      </span>
      <div className="flex flex-col gap-1.5 min-w-0 flex-1">
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-[13px] text-muted min-w-0">
          <span className="min-w-0 break-words"><b className="text-ink">{who}</b> · <span title={fmtWhen(note.created_at)}>{fmtDay(note.created_at)}</span></span>
          {note.edited_at && <span title={fmtWhen(note.edited_at)}>· edited</span>}
          <span className="flex-1" />
          {!editing && canEdit && (
            <Button size="sm" variant="ghost" icon={Pencil} disabled={busy} onClick={() => { setDraft(note.body); setEditing(true); }}>Edit</Button>
          )}
          {!editing && canDelete && (
            <Button size="sm" variant="ghost" icon={Trash2} disabled={busy} onClick={() => onDelete(note)} className="!text-red hover:!bg-red-container">Delete</Button>
          )}
        </div>
        {editing ? (
          <>
            <TextArea label="Edit note" value={draft} onChange={(e) => setDraft(e.target.value)} maxLength={NOTE_MAX} rows={3} hint={counter(draft)} autoFocus />
            <div className="flex justify-end gap-2">
              <Button size="sm" onClick={() => setEditing(false)} disabled={busy}>Cancel</Button>
              <Button size="sm" variant="primary" onClick={save} busy={busy} disabled={!changed}>Save</Button>
            </div>
          </>
        ) : (
          <div className="text-sm text-body whitespace-pre-wrap break-words">{note.body}</div>
        )}
      </div>
    </li>
  );
};

/**
 * "Notes": private notes about a person. Every admin role reads them; write roles add; the author edits; the author or
 * any super admin deletes (after a confirm). The logs say a note was changed, never what it said.
 */
const UserNotesCard = ({ token, user, writable, isSuper }) => {
  const notify = useNotify();
  const askConfirm = useConfirm();
  const [notes, setNotes] = useState(null);
  const [error, setError] = useState(null);
  const [loading, setLoading] = useState(true);
  const [draft, setDraft] = useState('');
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      setNotes((await getNotes(token, user.id)).items);
      setError(null);
    } catch (err) {
      setError(errorMessage(err, 'Failed to load notes'));
    } finally {
      setLoading(false);
    }
  }, [token, user.id]);

  useEffect(() => { load(); }, [load]);

  // Runs one write: a notice, then the list is read again.
  const write = async (action, success) => {
    setBusy(true);
    let ok = false;
    try {
      await action();
      notify('success', success);
      ok = true;
    } catch (err) {
      notify('error', actionErrorMessage(err, 'Something went wrong', fmtWhen));
    }
    await load();
    setBusy(false);
    return ok;
  };

  const add = async () => {
    if (await write(() => addNote(token, user.id, draft.trim()), 'Note added.')) setDraft('');
  };

  const edit = (note, text) => write(() => editNote(token, note.id, text), 'Note saved.');

  const remove = async (note) => {
    const ok = await askConfirm({
      title: 'Delete this note?',
      message: note.mine
        ? 'The note is deleted for every admin. This can\'t be undone.'
        : `This is ${note.admin_name || note.admin_email || 'another admin'}'s note. It is deleted for every admin and this can't be undone.`,
      confirmLabel: 'Delete note',
      tone: 'danger',
    });
    if (ok) await write(() => deleteNote(token, note.id), 'Note deleted.');
  };

  return (
    <Card
      title="Notes"
      subtitle="Only admins see these"
      actions={notes && <ReloadButton label="Reload notes" onClick={() => { setLoading(true); load(); }} loading={loading} />}
    >
      {writable && (
        <div className="flex flex-col gap-2">
          <TextArea label="New note" value={draft} onChange={(e) => setDraft(e.target.value)} maxLength={NOTE_MAX} rows={3}
            placeholder="Write a note, like “called on Viber, will pay Friday”" hint={counter(draft)} />
          <div className="flex justify-end">
            <Button variant="primary" size="sm" onClick={add} busy={busy} disabled={!draft.trim()}>Add note</Button>
          </div>
        </div>
      )}

      {loading && !notes && (
        <div aria-busy="true" aria-label="Loading notes" className="flex flex-col gap-3">
          <Skeleton className="h-3 w-2/3" />
          <Skeleton className="h-3 w-1/2" />
        </div>
      )}

      {error && <ErrorState title={error} onRetry={() => { setLoading(true); load(); }} />}

      {notes && notes.length === 0 && <div className="text-sm text-muted">No notes yet.</div>}

      {notes && notes.length > 0 && (
        <ul className="list-none m-0 p-0 flex flex-col">
          {notes.map((n) => (
            <NoteItem
              key={n.id}
              note={n}
              canEdit={writable && n.mine}
              canDelete={writable && (n.mine || isSuper)}
              busy={busy}
              onEdit={edit}
              onDelete={remove}
            />
          ))}
        </ul>
      )}
    </Card>
  );
};

export default UserNotesCard;

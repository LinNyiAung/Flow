import { useCallback, useEffect, useMemo, useState } from 'react';
import { Plus } from 'lucide-react';
import { createTag, errorMessage, getTags, setUserTags } from './api';
import { Badge, Button, ErrorState, Modal, Skeleton, TextField } from './kit';
import { tagTone } from './people';
import { actionErrorMessage } from './refusals';
import { useNotify } from './ui';
import { useDiscardClose } from './useDiscardClose';

const sameIds = (a, b) => a.length === b.length && a.every((id) => b.includes(id));

/**
 * "Tags for <name>": a search box, a tick list of every tag, and "Create tag ..." when nothing has the typed name
 * (a new tag is grey; its colour is changed in Settings). Saving replaces the person's tags. Write roles only.
 * `onSaved` runs after a save so the page can re-read the person.
 */
const TagPicker = ({ token, user, onClose, onSaved }) => {
  const notify = useNotify();
  const startIds = useMemo(() => (user.tags || []).map((t) => t.id), [user.tags]);
  const [tags, setTags] = useState(null);
  const [loadError, setLoadError] = useState(null);
  const [picked, setPicked] = useState(startIds);
  const [search, setSearch] = useState('');
  const [saving, setSaving] = useState(false);
  const [creating, setCreating] = useState(false);
  const [error, setError] = useState('');

  const load = useCallback(async () => {
    try {
      setTags((await getTags(token)).items);
      setLoadError(null);
    } catch (err) {
      setLoadError(errorMessage(err, 'Failed to load tags'));
    }
  }, [token]);
  useEffect(() => { load(); }, [load]);

  const dirty = !sameIds(picked, startIds);
  const requestClose = useDiscardClose(dirty, onClose, 'You have changed the ticks but not saved them.');

  const text = search.trim();
  const shown = (tags || []).filter((t) => t.name.toLowerCase().includes(text.toLowerCase()));
  const exists = (tags || []).some((t) => t.name.toLowerCase() === text.toLowerCase());

  const toggle = (id) => setPicked((ids) => (ids.includes(id) ? ids.filter((x) => x !== id) : [...ids, id]));

  const create = async () => {
    setCreating(true);
    setError('');
    try {
      const tag = await createTag(token, { name: text, tone: 'grey' });
      setTags((list) => [...(list || []), { ...tag, count: 0 }]);
      setPicked((ids) => [...ids, tag.id]);
      setSearch('');
    } catch (err) {
      setError(actionErrorMessage(err, 'Failed to create the tag'));
    } finally {
      setCreating(false);
    }
  };

  const save = async () => {
    setSaving(true);
    setError('');
    try {
      await setUserTags(token, user.id, picked);
    } catch (err) {
      setError(actionErrorMessage(err, 'Failed to save the tags'));
      setSaving(false);
      return;
    }
    notify('success', 'Tags saved.');
    onClose();
    try { await onSaved(); } catch { notify('error', 'Saved, but the details could not be refreshed. Go back to the list and open this person again.'); }
  };

  return (
    <Modal
      title={`Tags for ${user.name || user.email}`}
      size="sm"
      onClose={saving ? () => {} : requestClose}
      closeOnBackdrop={false}
      footer={(
        <>
          <Button onClick={requestClose} disabled={saving}>Cancel</Button>
          <Button variant="primary" onClick={save} busy={saving} disabled={!dirty || !tags}>Save tags</Button>
        </>
      )}
    >
      <TextField label="Find or create a tag" value={search} onChange={(e) => setSearch(e.target.value)} maxLength={24} autoFocus />

      {!tags && !loadError && (
        <div aria-busy="true" aria-label="Loading tags" className="flex flex-col gap-2">
          <Skeleton className="h-4 w-1/2" />
          <Skeleton className="h-4 w-1/3" />
        </div>
      )}
      {loadError && <ErrorState title={loadError} onRetry={load} />}

      {tags && (
        <ul className="list-none m-0 p-0 flex flex-col max-h-[260px] overflow-y-auto">
          {shown.map((t) => (
            <li key={t.id}>
              <label className="flex items-center gap-3 py-2 cursor-pointer min-w-0">
                <input type="checkbox" className="w-4 h-4 flex-shrink-0 accent-jade" checked={picked.includes(t.id)} onChange={() => toggle(t.id)} />
                <Badge tone={tagTone(t.tone)} className="min-w-0 max-w-full"><span className="truncate">{t.name}</span></Badge>
              </label>
            </li>
          ))}
          {shown.length === 0 && !text && <li className="text-sm text-muted py-2">No tags yet. Type a name to create one.</li>}
        </ul>
      )}

      {tags && text && !exists && (
        <div>
          <Button size="sm" icon={Plus} onClick={create} busy={creating}>Create tag “{text}”</Button>
        </div>
      )}

      {error && <div role="alert" className="text-xs text-red break-words">{error}</div>}
    </Modal>
  );
};

export default TagPicker;

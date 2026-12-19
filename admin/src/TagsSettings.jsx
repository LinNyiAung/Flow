import { useEffect, useState } from 'react';
import { Trash2 } from 'lucide-react';
import { deleteTag, errorMessage, getTags, updateTag } from './api';
import { Badge, Button, Card, ErrorState, Skeleton, SelectField, TextField } from './kit';
import { TAG_TONES, peopleCount, tagTone } from './people';
import { actionErrorMessage } from './refusals';
import { useConfirm, useNotify } from './ui';

const TONE_LABELS = { jade: 'Jade', gold: 'Gold', blue: 'Blue', red: 'Red', grey: 'Grey' };

const TagRow = ({ tag, onSaved, onDeleted, token }) => {
  const notify = useNotify();
  const askConfirm = useConfirm();
  const [name, setName] = useState(tag.name);
  const [tone, setTone] = useState(tagTone(tag.tone));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  const trimmed = name.trim();
  const changed = trimmed !== tag.name || tone !== tagTone(tag.tone);
  const valid = trimmed.length >= 1 && trimmed.length <= 24;

  const save = async () => {
    setBusy(true);
    setError('');
    try {
      const body = {};
      if (trimmed !== tag.name) body.name = trimmed;
      if (tone !== tagTone(tag.tone)) body.tone = tone;
      const saved = await updateTag(token, tag.id, body);
      onSaved({ ...tag, ...saved });
      setName(saved.name);
      notify('success', `Saved “${saved.name}”.`);
    } catch (err) {
      setError(actionErrorMessage(err, 'Failed to save the tag'));
    }
    setBusy(false);
  };

  const remove = async () => {
    const people = peopleCount(tag.count ?? 0);
    const ok = await askConfirm({
      title: `Delete “${tag.name}”?`,
      message: `It is removed from ${people}. This can't be undone.`,
      confirmLabel: 'Delete tag',
      tone: 'danger',
      errorText: 'Failed to delete the tag',
      run: () => deleteTag(token, tag.id),
    });
    if (!ok) return;
    notify('success', `Deleted “${tag.name}”.`);
    onDeleted(tag.id);
  };

  return (
    <li className="flex flex-col gap-2 py-3 border-b border-line-soft last:border-b-0 min-w-0">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 min-w-0">
        <Badge tone={tagTone(tag.tone)} className="min-w-0 max-w-full"><span className="truncate">{tag.name}</span></Badge>
        <span className="text-[13px] text-muted">{peopleCount(tag.count ?? 0)}</span>
      </div>
      <div className="flex flex-wrap items-end gap-2">
        <TextField label="Name" value={name} onChange={(e) => setName(e.target.value)} maxLength={24} disabled={busy}
          className="flex-1 basis-[180px]" />
        <SelectField label="Colour" value={tone} onChange={(e) => setTone(e.target.value)} disabled={busy} className="basis-[120px] flex-none !w-[120px]">
          {TAG_TONES.map((t) => <option key={t} value={t}>{TONE_LABELS[t]}</option>)}
        </SelectField>
        <Button variant="primary" onClick={save} busy={busy} disabled={!changed || !valid}>Save</Button>
        <Button variant="danger" icon={Trash2} onClick={remove} disabled={busy}>Delete</Button>
      </div>
      {error && <div role="alert" className="text-xs text-red break-words">{error}</div>}
    </li>
  );
};

/**
 * Settings → "Tags" (write roles): every tag as a chip with how many people have it, a name box, a colour and Save,
 * and Delete behind a confirmation that says how many people lose it. New tags are made from a person's tag picker.
 */
const TagsSettings = ({ token }) => {
  const [tags, setTags] = useState(null);
  const [loadError, setLoadError] = useState(null);

  const [attempt, setAttempt] = useState(0);   // Retry bumps it to read the list again
  useEffect(() => {
    let cancelled = false;
    getTags(token)
      .then((data) => { if (!cancelled) { setTags(data.items); setLoadError(null); } })
      .catch((err) => { if (!cancelled) setLoadError(errorMessage(err, 'Failed to load tags')); });
    return () => { cancelled = true; };
  }, [token, attempt]);

  return (
    <Card title="Tags" subtitle="Labels for people. Only admins see them.">
      {loadError && <ErrorState title={loadError} onRetry={() => { setLoadError(null); setAttempt((n) => n + 1); }} />}
      {!tags && !loadError && (
        <div aria-busy="true" aria-label="Loading tags" className="flex flex-col gap-3">
          <Skeleton className="h-5 w-1/3" />
          <Skeleton className="h-10 w-full" />
          <Skeleton className="h-5 w-1/4" />
        </div>
      )}
      {tags && tags.length === 0 && (
        <p className="m-0 text-sm text-muted">No tags yet. Make one from a person's page, with "Add tag".</p>
      )}
      {tags && tags.length > 0 && (
        <ul className="list-none m-0 p-0 flex flex-col">
          {tags.map((tag) => (
            <TagRow
              key={tag.id}
              tag={tag}
              token={token}
              onSaved={(saved) => setTags((list) => list.map((t) => (t.id === saved.id ? saved : t)))}
              onDeleted={(id) => setTags((list) => list.filter((t) => t.id !== id))}
            />
          ))}
        </ul>
      )}
    </Card>
  );
};

export default TagsSettings;

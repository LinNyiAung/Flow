import { useState, useEffect } from 'react';
import { RotateCcw, AlertCircle, AlertTriangle } from 'lucide-react';
import { apiRequest, errorMessage, ApiError } from './api';
import { ConfirmDialog } from './ui';
import { Badge, Button, textAreaClass } from './kit';
import { Counter } from './AppControlParts';
import { languagesText, editorId } from './textsShared';

export const MAX_TEXT = 1000;
const LANGS = [
  { id: 'en', label: 'English' },
  { id: 'my', label: 'Myanmar' },
];

const detailMessage = (err) => {
  if (err instanceof ApiError && err.detail && typeof err.detail === 'object' && !Array.isArray(err.detail)) {
    return err.detail.message || err.message;
  }
  return errorMessage(err, 'Request failed');
};
const isConflict = (err) => err instanceof ApiError && err.status === 409;

/**
 * One language of one text: the editor and its default. It keeps its own draft and talks to the server one language
 * at a time (the version check and the 409 conflict flow are unchanged). The page's "Save N changes" and the row's
 * Reset reach it through `registry`: it lists itself there with `save` / `reset` and tells the page when it holds an
 * unsaved edit.
 */
const LangEditor = ({ textKey, area, lang, label, def, override, writable, locked, token, registry, onChanged, onReload }) => {
  const current = override ? override.text : def;
  const [value, setValue] = useState(current);
  const [base, setBase] = useState(current); // what the box held when it was last in step with the server
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);   // { message, conflict }
  const [reloading, setReloading] = useState(false);
  const [reloaded, setReloaded] = useState(false); // after a conflict the page refetched: show the server's text next to the draft

  // The server's text changed under us (saved here, reset, or reloaded): follow it unless the person is typing.
  if (current !== base) {
    setBase(current);
    if (value === base) setValue(current);
  }

  const dirty = value !== current;
  const tooLong = value.length > MAX_TEXT;
  const path = `/api/admin/texts/${encodeURIComponent(textKey)}/${lang}`;
  const id = editorId(textKey, lang);

  // Resolves true when the text is saved, false when it could not be (the reason shows under the box).
  const save = async () => {
    if (tooLong) {
      setError({ message: `Too long: at most ${MAX_TEXT} characters (now ${value.length}).`, conflict: false });
      return false;
    }
    setBusy(true);
    setError(null);
    try {
      const res = await apiRequest(path, {
        token, method: 'PUT', body: { text: value, version: override ? override.version : null },
      });
      // The server trims, and answers null when the text equals the default (no override is kept).
      setValue(res ? res.text : def);
      setReloaded(false);
      onChanged(lang, res);
      return true;
    } catch (err) {
      setError({ message: detailMessage(err), conflict: isConflict(err) });
      return false;
    } finally {
      setBusy(false);
    }
  };

  const reset = async () => {
    setBusy(true);
    setError(null);
    try {
      await apiRequest(path, { token, method: 'DELETE', params: { version: override.version } });
      setValue(def);
      setReloaded(false);
      onChanged(lang, null);
    } catch (err) {
      setError({ message: detailMessage(err), conflict: isConflict(err) });
    } finally {
      setBusy(false);
    }
  };

  // The latest save / reset, for the page's "Save N changes" and the row's Reset.
  useEffect(() => {
    registry.savers.set(id, { area, key: textKey, save, reset, dirty, hasOverride: !!override });
  });
  useEffect(() => () => { registry.savers.delete(id); }, [registry, id]);
  useEffect(() => {
    registry.onDirty(id, area, dirty, textKey);
    return () => registry.onDirty(id, area, false, textKey);
  }, [registry, id, area, dirty, textKey]);

  // Refetch after a conflict. The draft stays; the server's current text is shown beside it so the redo is deliberate.
  const reloadText = async () => {
    setReloading(true);
    const failed = await onReload();
    setReloading(false);
    if (failed) {
      setError({ message: failed, conflict: true });
    } else {
      setError(null);
      setReloaded(true);
    }
  };

  return (
    <div className="min-w-0 flex flex-col gap-1.5">
      <label htmlFor={id} className="text-xs font-bold text-body">{label}</label>
      <textarea id={id} lang={lang} rows={2} value={value} readOnly={!writable || busy || locked}
        aria-invalid={tooLong ? 'true' : undefined}
        onChange={(e) => setValue(e.target.value)} className={`${textAreaClass} !min-h-[64px]`} />
      {value.length >= MAX_TEXT - 100 && <Counter value={value} max={MAX_TEXT} />}

      {override && (
        <div className="text-xs text-muted leading-normal">
          <b className="font-bold text-body">Default: </b>
          <span lang={lang} className="whitespace-pre-wrap break-words">{def}</span>
        </div>
      )}
      {override?.invalid && (
        <div role="alert" className="flex items-start gap-1.5 text-xs text-gold">
          <AlertTriangle size={14} aria-hidden="true" className="flex-shrink-0 mt-px" />
          <span className="min-w-0 break-words">
            Your edit no longer fits this text ({override.invalid}); the default is used. Fix it and save, or reset.
          </span>
        </div>
      )}
      {reloaded && dirty && (
        <div className="px-3 py-2.5 bg-gold-container rounded-xl text-xs text-gold">
          <div className="font-bold mb-1">Someone else changed this. The text on the server now (your typing is kept above):</div>
          <div lang={lang} className="whitespace-pre-wrap break-words text-ink">{current}</div>
        </div>
      )}

      {error && (
        <div role="alert" className="px-3 py-2.5 bg-red-container rounded-xl text-xs text-red-deep">
          <div className="flex items-start gap-1.5 min-w-0">
            <AlertCircle size={14} aria-hidden="true" className="flex-shrink-0 mt-px text-red" />
            <span className="min-w-0 break-words">{error.message}</span>
          </div>
          {error.conflict && (
            <Button size="sm" onClick={reloadText} disabled={reloading} className="mt-2">
              {reloading ? 'Reloading...' : 'Reload this text'}
            </Button>
          )}
        </div>
      )}
    </div>
  );
};

const TextRow = ({ item, writable, locked, hidden, token, registry, onChanged, onReload }) => {
  const [confirming, setConfirming] = useState(false);
  const [resetting, setResetting] = useState(false);
  const editedLangs = LANGS.filter((l) => item.override?.[l.id]).map((l) => l.id);
  const changed = editedLangs.length > 0;
  const defaultChanged = LANGS.some((l) => item.override?.[l.id]?.default_changed && !item.override[l.id].invalid);

  // One Reset for the text: it removes the edit in each language that has one (a request per language).
  const resetRow = async () => {
    setResetting(true);
    for (const lang of editedLangs) {
      await registry.savers.get(editorId(item.key, lang))?.reset();
    }
    setResetting(false);
    setConfirming(false);
  };

  return (
    <div className={`py-4 border-b border-line-soft last:border-b-0 flex flex-col gap-2.5${hidden ? ' hidden' : ''}`}>
      <div className="flex flex-wrap items-center gap-2 min-w-0">
        <code className="inline-block max-w-full font-mono text-xs text-body bg-page border border-line-soft px-1.5 py-0.5 rounded-md break-all">{item.key}</code>
        {changed && <Badge tone="gold">Changed</Badge>}
        {defaultChanged && <span title="Check that your text still fits."><Badge tone="gold">Default changed since your edit</Badge></span>}
        <span className="flex-1" />
        {writable && changed && (
          <Button variant="ghost" size="sm" icon={RotateCcw} onClick={() => setConfirming(true)} disabled={resetting}
            aria-label={`Reset ${item.key} to the default`}>
            Reset
          </Button>
        )}
      </div>
      <div className="text-xs text-muted">
        {item.placeholders.length
          ? `Must keep: ${item.placeholders.map((p) => `{${p}}`).join(', ')}`
          : 'No placeholders'}
      </div>
      <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
        {LANGS.map((l) => (
          <LangEditor key={l.id} textKey={item.key} area={item.area} lang={l.id} label={l.label}
            def={item.default[l.id] ?? ''} override={item.override?.[l.id] ?? null}
            writable={writable} locked={locked} token={token} registry={registry}
            onChanged={(lang, ov) => onChanged(item.key, lang, ov)}
            onReload={() => onReload()} />
        ))}
      </div>

      {confirming && (
        <ConfirmDialog
          title="Reset to the default?"
          confirmLabel="Reset"
          busy={resetting}
          onCancel={() => setConfirming(false)}
          onConfirm={resetRow}
          message={`Your ${languagesText(editedLangs)} text for ${item.key} is removed and the built-in default is used again.`}
        />
      )}
    </div>
  );
};

export default TextRow;

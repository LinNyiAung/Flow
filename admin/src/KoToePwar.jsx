import { useState, useEffect, useCallback } from 'react';
import { RefreshCw, AlertCircle, AlertTriangle, Save, RotateCcw, Play } from 'lucide-react';
import { getPersona, savePersona, resetPersona, tryPersona, errorMessage, canWrite, ApiError } from './api';
import { useConfirm, useNotify } from './ui';
import { card, field } from './appControlShared';

const FALLBACK_MAX = 1500;

const CARDS = [
  {
    which: 'personality',
    title: 'Personality',
    usedIn: 'Chat and every report',
    saveTitle: "Save Ko Toe Pwar's personality?",
    resetTitle: "Reset Ko Toe Pwar's personality?",
  },
  {
    which: 'myanmar',
    title: 'How he speaks Myanmar',
    usedIn: 'Chat and the Myanmar version of every report',
    saveTitle: 'Save how he speaks Myanmar?',
    resetTitle: 'Reset how he speaks Myanmar?',
  },
];

const isConflict = (err) => err instanceof ApiError && err.status === 409;

const ErrorLine = ({ message, children }) => (
  <div role="alert" className="mt-2 p-2.5 bg-red-500/5 border border-red-500/20 rounded-lg text-xs text-red-300">
    <div className="flex items-start gap-1.5 min-w-0">
      <AlertCircle size={14} className="flex-shrink-0 mt-px" />
      <span className="min-w-0 break-words">{message}</span>
    </div>
    {children}
  </div>
);

/** One of the two texts: editor, badges, Save and Reset. The draft lives in the parent so "Try it" can use it. */
const PersonaCard = ({ spec, entry, max, value, onValue, writable, token, onSaved, onReload }) => {
  const askConfirm = useConfirm();
  const notify = useNotify();
  const override = entry.override;
  const current = override ? override.text : entry.default;
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null); // { message, conflict }
  const [reloading, setReloading] = useState(false);
  const [reloaded, setReloaded] = useState(false); // after a conflict the text was refetched: show the server's text beside the draft

  const dirty = value !== current;
  const empty = value.trim().length === 0;
  const tooLong = value.length > max;
  const id = `persona-${spec.which}`;

  const fail = (err, fallback) => setError({ message: errorMessage(err, fallback), conflict: isConflict(err) });

  const save = () => askConfirm({
    title: spec.saveTitle,
    message: 'It applies to every chat and report within a minute.',
    confirmLabel: 'Save',
    tone: 'warn',
    errorText: 'Could not save',
    run: async () => {
      setBusy(true);
      setError(null);
      try {
        const res = await savePersona(token, spec.which, value, override ? override.version : null);
        setReloaded(false);
        onSaved(spec.which, res); // null when the text equals the original: nothing stays stored
        notify('success', `${spec.title} saved`);
      } catch (err) {
        fail(err, 'Could not save');
      } finally {
        setBusy(false);
      }
    },
  });

  const reset = () => askConfirm({
    title: spec.resetTitle,
    message: 'Your version is removed and the original text is used again.',
    confirmLabel: 'Reset to original',
    errorText: 'Could not reset',
    run: async () => {
      setBusy(true);
      setError(null);
      try {
        await resetPersona(token, spec.which, override.version);
        setReloaded(false);
        onSaved(spec.which, null);
        notify('success', `${spec.title} reset to the original`);
      } catch (err) {
        fail(err, 'Could not reset');
      } finally {
        setBusy(false);
      }
    },
  });

  // The draft stays; the server's current text is shown under the box so the redo is deliberate (as in the Texts tab).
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
    <div className={`${card} p-4 md:p-6 min-w-0`}>
      <div className="flex flex-wrap items-center gap-2 mb-1">
        <h2 className="text-base font-bold text-slate-100">{spec.title}</h2>
        {override && (
          <span className="text-[10px] font-bold uppercase tracking-wide px-1.5 py-0.5 rounded bg-blue-500/15 text-blue-300">
            Changed from the original
          </span>
        )}
      </div>
      <p className="text-xs text-slate-400 mb-3">Used in: {spec.usedIn}</p>

      <label htmlFor={id} className="sr-only">{spec.title}</label>
      <textarea id={id} rows={10} value={value} readOnly={!writable || busy}
        onChange={(e) => onValue(spec.which, e.target.value)}
        className={`${field} resize-y leading-relaxed`} />
      <div className={`text-xs mt-1 ${tooLong ? 'text-red-300' : 'text-slate-500'}`}>
        {value.length.toLocaleString()} / {max.toLocaleString()}
      </div>

      {override?.invalid && (
        <div role="alert" className="mt-2 flex items-start gap-1.5 text-xs text-amber-300">
          <AlertTriangle size={14} className="flex-shrink-0 mt-px" />
          <span className="min-w-0 break-words">
            The saved text no longer fits ({override.invalid}), so the original is used. Fix it and save, or reset.
          </span>
        </div>
      )}
      {reloaded && dirty && (
        <div className="mt-2 p-2.5 bg-amber-500/5 border border-amber-500/20 rounded-lg text-xs text-amber-200">
          <div className="font-semibold mb-1">Someone else changed this. The text on the server now (your typing is kept above):</div>
          <div lang={spec.which === 'myanmar' ? 'my' : undefined} data-testid={`${id}-server-text`}
            className="whitespace-pre-wrap break-words text-slate-300">{current}</div>
        </div>
      )}
      {override?.default_changed && !override.invalid && (
        <div className="mt-2 flex items-start gap-1.5 text-xs text-amber-300">
          <AlertTriangle size={14} className="flex-shrink-0 mt-px" />
          <span>The original changed since your edit. Check that your text still fits.</span>
        </div>
      )}

      {error && (
        <ErrorLine message={error.message}>
          {error.conflict && (
            <button type="button" onClick={reloadText} disabled={reloading}
              className="mt-2 px-3 py-1 bg-red-500/15 border border-red-500/30 rounded-lg text-red-200 font-semibold hover:bg-red-500/25 disabled:opacity-40">
              {reloading ? 'Reloading...' : 'Reload this text'}
            </button>
          )}
        </ErrorLine>
      )}

      {writable && (
        <div className="mt-3 flex flex-wrap items-center gap-2">
          <button type="button" onClick={save} disabled={busy || !dirty || empty || tooLong}
            className="px-4 py-2 bg-blue-500 hover:bg-blue-600 rounded-xl text-white text-sm font-semibold flex items-center gap-1.5 disabled:opacity-40 disabled:cursor-not-allowed">
            {busy ? <RefreshCw size={14} className="animate-spin" /> : <Save size={14} />}
            Save
          </button>
          {override && (
            <button type="button" onClick={reset} disabled={busy}
              className="px-4 py-2 bg-slate-500/20 border border-slate-500/30 hover:bg-slate-500/30 rounded-xl text-slate-300 text-sm font-semibold flex items-center gap-1.5 disabled:opacity-40">
              <RotateCcw size={14} /> Reset to original
            </button>
          )}
          {dirty && !busy && <span className="text-xs text-slate-400">Unsaved</span>}
        </div>
      )}
    </div>
  );
};

const Answer = ({ label, lang, text }) => (
  <div className="min-w-0">
    <div className="text-xs font-semibold text-slate-400 mb-1.5">{label}</div>
    <div lang={lang} className="p-3 bg-slate-900/50 border border-slate-600/30 rounded-xl text-sm text-slate-100 whitespace-pre-wrap break-words">
      {text}
    </div>
  </div>
);

/** Runs the texts in the boxes (saved or not) on the built-in sample book. */
const TryIt = ({ token, personality, myanmar }) => {
  const [kind, setKind] = useState('chat');
  const [question, setQuestion] = useState('');
  const [running, setRunning] = useState(false);
  const [error, setError] = useState(null);
  const [result, setResult] = useState(null); // { kind, answer } or { kind, english, myanmar }

  const run = async () => {
    setRunning(true);
    setError(null);
    try {
      const q = question.trim();
      const res = await tryPersona(token, {
        kind,
        question: kind === 'chat' && q ? q : null,
        personality,
        myanmar,
      });
      setResult({ kind, ...res });
    } catch (err) {
      setError(errorMessage(err, 'The try did not work'));
    } finally {
      setRunning(false);
    }
  };

  return (
    <div className={`${card} p-4 md:p-6 min-w-0`}>
      <h2 className="text-base font-bold text-slate-100 mb-3">Try it</h2>

      <div role="group" aria-label="What to try" className="flex flex-wrap gap-2 mb-3">
        {[{ id: 'chat', label: 'Chat' }, { id: 'report', label: 'Weekly report' }].map((o) => (
          <button key={o.id} type="button" aria-pressed={kind === o.id} onClick={() => setKind(o.id)} disabled={running}
            className={`px-4 py-2 rounded-xl text-sm font-semibold border disabled:opacity-60 ${kind === o.id
              ? 'bg-blue-500/20 border-blue-500/40 text-blue-200'
              : 'bg-slate-500/20 border-slate-500/30 text-slate-300 hover:bg-slate-500/30'}`}>
            {o.label}
          </button>
        ))}
      </div>

      {kind === 'chat' && (
        <input type="text" aria-label="Question" placeholder="How am I doing this month?" value={question}
          onChange={(e) => setQuestion(e.target.value)} disabled={running}
          onKeyDown={(e) => { if (e.key === 'Enter' && !running) run(); }}
          className={`${field} mb-3`} />
      )}

      <button type="button" onClick={run} disabled={running}
        className="px-4 py-2 bg-blue-500 hover:bg-blue-600 rounded-xl text-white text-sm font-semibold flex items-center gap-1.5 disabled:opacity-40 disabled:cursor-not-allowed">
        {running ? <RefreshCw size={14} className="animate-spin" /> : <Play size={14} />}
        {running ? 'Trying...' : 'Try it'}
      </button>
      <p className="text-xs text-slate-500 mt-2">
        Uses the texts in the boxes above, saved or not. Each try costs a fraction of a cent.
      </p>

      {error && <ErrorLine message={error} />}

      {result && !error && (
        <div className="mt-4">
          {result.kind === 'chat' ? (
            <Answer label="Answer" lang={undefined} text={result.answer} />
          ) : (
            <div className="grid grid-cols-1 min-[700px]:grid-cols-2 gap-4">
              <Answer label="English" lang="en" text={result.english} />
              <Answer label="Myanmar" lang="my" text={result.myanmar} />
            </div>
          )}
        </div>
      )}
    </div>
  );
};

const KoToePwar = ({ token, adminRole }) => {
  const writable = canWrite(adminRole);
  const [data, setData] = useState(null);
  // Per text: the box content, and the server text it last matched (so a typed draft survives a reload).
  const [edit, setEdit] = useState({ personality: { draft: '', base: null }, myanmar: { draft: '', base: null } });
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState(null);

  const currentOf = (d, which) => (d.texts[which].override ? d.texts[which].override.text : d.texts[which].default);

  // Follow the server's text for a box unless the person has typed in it (the Texts tab does the same).
  const apply = useCallback((d) => {
    setData(d);
    setEdit((prev) => {
      const next = {};
      for (const { which } of CARDS) {
        const cur = currentOf(d, which);
        const { draft, base } = prev[which];
        next[which] = { draft: base === null || draft === base ? cur : draft, base: cur };
      }
      return next;
    });
  }, []);

  const fetchData = useCallback(async () => {
    try {
      apply(await getPersona(token));
      setLoadError(null);
    } catch (err) {
      setLoadError(errorMessage(err, 'Failed to load'));
    } finally {
      setLoading(false);
    }
  }, [token, apply]);

  useEffect(() => {
    fetchData();
  }, [fetchData]);

  const reloadAll = () => {
    setLoading(true);
    fetchData();
  };

  // After a conflict: resolves to null on success or an error message. Typed drafts are kept.
  const reloadOne = async () => {
    try {
      apply(await getPersona(token));
      setLoadError(null);
      return null;
    } catch (err) {
      return errorMessage(err, 'Failed to reload this text');
    }
  };

  // After a save or reset: the box shows what the server now holds (null override = the original text).
  const onSaved = (which, override) => {
    const text = override ? override.text : data.texts[which].default;
    setData((d) => ({ ...d, texts: { ...d.texts, [which]: { ...d.texts[which], override } } }));
    setEdit((e) => ({ ...e, [which]: { draft: text, base: text } }));
  };
  const onValue = (which, text) => setEdit((e) => ({ ...e, [which]: { ...e[which], draft: text } }));

  if (loading && !data) {
    return <div className="flex items-center justify-center p-20"><RefreshCw size={32} className="animate-spin text-blue-500" /></div>;
  }

  return (
    <div className="animate-slideIn">
      <div className="mb-8 mt-2 md:mt-0 flex items-start justify-between gap-4">
        <div className="min-w-0">
          <h1 className="text-3xl md:text-4xl font-bold mb-2 bg-gradient-to-br from-slate-100 to-slate-400 bg-clip-text text-transparent">
            Ko Toe Pwar
          </h1>
          <p className="text-slate-400 font-medium text-sm md:text-base">
            Edit his personality and how he speaks Myanmar{writable ? '' : ' (read-only)'}. The rules about money and figures stay fixed.
          </p>
        </div>
        <button onClick={reloadAll} title="Reload" aria-label="Reload"
          className="p-3 bg-slate-500/20 border border-slate-400/20 rounded-xl text-slate-400 hover:bg-slate-500/30 flex-shrink-0">
          <RefreshCw size={18} className={loading ? 'animate-spin' : ''} />
        </button>
      </div>

      {loadError && (
        <div className="p-6 bg-red-500/5 border border-red-500/20 rounded-2xl flex flex-col md:flex-row items-start md:items-center gap-4 mb-6">
          <AlertCircle size={22} className="text-red-400 flex-shrink-0" />
          <div className="flex-1 text-sm text-red-300 min-w-0 break-words">{loadError}</div>
          <button onClick={reloadAll} className="px-4 py-2 bg-red-500/15 border border-red-500/30 rounded-lg text-red-300 text-sm font-semibold hover:bg-red-500/25 flex items-center gap-2">
            <RefreshCw size={14} /> Retry
          </button>
        </div>
      )}

      {data && (
        <div className="space-y-6">
          {CARDS.map((spec) => (
            <PersonaCard key={spec.which} spec={spec} entry={data.texts[spec.which]} max={data.max || FALLBACK_MAX}
              value={edit[spec.which].draft} onValue={onValue} writable={writable} token={token}
              onSaved={onSaved} onReload={reloadOne} />
          ))}
          {writable && <TryIt token={token} personality={edit.personality.draft} myanmar={edit.myanmar.draft} />}
        </div>
      )}
    </div>
  );
};

export default KoToePwar;

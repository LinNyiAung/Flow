import { useState, useEffect, useCallback } from 'react';
import { AlertCircle, AlertTriangle, RotateCcw } from 'lucide-react';
import { getPersona, savePersona, resetPersona, tryPersona, errorMessage, canWrite, ApiError } from './api';
import { useConfirm, useNotify } from './ui';
import { Badge, Button, Card, ErrorState, PageHeader, ReloadButton, Segmented, Skeleton, TextArea, TextField, cx } from './kit';
import { fmtCount } from './numbers';
import mascotUrl from './assets/ko-toe-pwar.svg';

const FALLBACK_MAX = 1500;

const CARDS = [
  {
    which: 'personality',
    title: 'Personality',
    blurb: 'Who he is and how he talks to people.',
    usedIn: 'Chat and every report',
    saveTitle: "Save Ko Toe Pwar's personality?",
    resetTitle: "Reset Ko Toe Pwar's personality?",
  },
  {
    which: 'myanmar',
    title: 'How he speaks Myanmar',
    blurb: 'Rules for Myanmar replies.',
    usedIn: 'Chat and the Myanmar version of every report',
    saveTitle: 'Save how he speaks Myanmar?',
    resetTitle: 'Reset how he speaks Myanmar?',
  },
];

const isConflict = (err) => err instanceof ApiError && err.status === 409;

const ErrorLine = ({ message, children }) => (
  <div role="alert" className="p-3 bg-red-container text-red-deep rounded-xl text-[13px]">
    <div className="flex items-start gap-1.5 min-w-0">
      <AlertCircle size={14} aria-hidden="true" className="flex-shrink-0 mt-0.5 text-red" />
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
    <Card
      title={spec.title}
      subtitle={`${spec.blurb} Used in: ${spec.usedIn}.`}
      actions={(override || (writable && dirty && !busy)) && (
        <>
          {override && <Badge tone="gold">Changed from the original</Badge>}
          {writable && dirty && !busy && <Badge tone="blue">Unsaved</Badge>}
        </>
      )}
    >
      <div className="flex flex-col gap-1.5 min-w-0">
        <TextArea id={id} aria-label={spec.title} rows={10} value={value} readOnly={!writable || busy}
          onChange={(e) => onValue(spec.which, e.target.value)} />
        <div className={cx('text-xs', tooLong ? 'text-red font-semibold' : 'text-muted')}>
          {fmtCount(value.length)} of {fmtCount(max)} characters
        </div>
      </div>

      {override?.invalid && (
        <div role="alert" className="flex items-start gap-1.5 text-[13px] text-gold">
          <AlertTriangle size={14} aria-hidden="true" className="flex-shrink-0 mt-0.5" />
          <span className="min-w-0 break-words">
            The saved text no longer fits ({override.invalid}), so the original is used. Fix it and save, or reset.
          </span>
        </div>
      )}
      {reloaded && dirty && (
        <div className="p-3 bg-gold-container text-gold rounded-xl text-[13px]">
          <div className="font-bold mb-1">Someone else changed this. The text on the server now (your typing is kept above):</div>
          <div lang={spec.which === 'myanmar' ? 'my' : undefined} data-testid={`${id}-server-text`}
            className="whitespace-pre-wrap break-words text-body">{current}</div>
        </div>
      )}
      {override?.default_changed && !override.invalid && (
        <div className="flex items-start gap-1.5 text-[13px] text-gold">
          <AlertTriangle size={14} aria-hidden="true" className="flex-shrink-0 mt-0.5" />
          <span>The original changed since your edit. Check that your text still fits.</span>
        </div>
      )}

      {error && (
        <ErrorLine message={error.message}>
          {error.conflict && (
            <Button size="sm" onClick={reloadText} disabled={reloading} className="mt-2">
              {reloading ? 'Reloading...' : 'Reload this text'}
            </Button>
          )}
        </ErrorLine>
      )}

      {writable && (
        <div className="flex flex-wrap items-center gap-2">
          {override && (
            <Button size="sm" icon={RotateCcw} onClick={reset} disabled={busy}>
              Reset to original
            </Button>
          )}
          <span className="flex-1" />
          <Button variant="primary" busy={busy} onClick={save} disabled={!dirty || empty || tooLong}>
            Save
          </Button>
        </div>
      )}
    </Card>
  );
};

const Answer = ({ label, lang, text }) => (
  <div className="min-w-0 flex flex-col gap-1.5">
    <span className="text-xs font-bold text-body">{label}</span>
    <div lang={lang} className="px-3.5 py-3 bg-page border border-line-soft rounded-[14px] text-sm text-ink leading-relaxed whitespace-pre-wrap break-words">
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
    <Card title="Try it" subtitle="Uses the texts in the two boxes, saved or not. Each try costs a fraction of a cent.">
      <Segmented label="What to try" value={kind} className="self-start"
        options={[{ value: 'chat', label: 'Chat' }, { value: 'report', label: 'Weekly report' }]}
        onChange={(v) => { if (!running) setKind(v); }} />

      <div className="flex flex-wrap items-end gap-2">
        {kind === 'chat' && (
          <TextField type="text" label="Question" placeholder="How am I doing this month?" value={question}
            onChange={(e) => setQuestion(e.target.value)} disabled={running} className="flex-[1_1_200px]"
            onKeyDown={(e) => { if (e.key === 'Enter' && !running) run(); }} />
        )}
        <Button variant="primary" busy={running} onClick={run}>
          {running ? 'Trying...' : kind === 'chat' ? 'Ask' : 'Try it'}
        </Button>
      </div>

      {error && <ErrorLine message={error} />}

      {result && !error && (
        <div className="flex items-start gap-3">
          <img src={mascotUrl} alt="" width={36} height={36} className="flex-shrink-0 rounded-full mt-1" />
          <div className="flex-1 min-w-0">
            {result.kind === 'chat' ? (
              <Answer label="Answer" lang={undefined} text={result.answer} />
            ) : (
              <div className="grid grid-cols-1 gap-4">
                <Answer label="English" lang="en" text={result.english} />
                <Answer label="Myanmar" lang="my" text={result.myanmar} />
              </div>
            )}
          </div>
        </div>
      )}
    </Card>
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
    return (
      <div aria-busy="true" aria-label="Loading Ko Toe Pwar" className="flex flex-col gap-4">
        <Skeleton className="h-8 w-40" />
        <Skeleton className="h-64 w-full" />
      </div>
    );
  }

  return (
    <div className="animate-slideIn flex flex-col gap-6">
      <PageHeader
        group="AI"
        title="Ko Toe Pwar"
        description={`His personality and how he speaks.${writable ? ' Try a question before you save.' : ''}`}
        actions={<ReloadButton onClick={reloadAll} loading={loading} />}
      />

      {loadError && <ErrorState title={loadError} onRetry={reloadAll} />}

      {data && (
        <div className="flex flex-wrap gap-4 items-start">
          <div className="flex-[2_1_520px] min-w-0 flex flex-col gap-4">
            <Card>
              <div className="flex items-center gap-4">
                <img src={mascotUrl} alt="Ko Toe Pwar" width={56} height={56} className="flex-shrink-0 rounded-full" />
                <div className="min-w-0 flex flex-col gap-0.5">
                  <h2 className="m-0 text-base font-bold text-ink">Ko Toe Pwar</h2>
                  <p className="m-0 text-[13px] leading-normal text-muted">
                    The money helper inside the app. These words shape how he answers chat questions and writes every report.
                    The rules about money and figures stay fixed.
                  </p>
                </div>
              </div>
            </Card>
            {CARDS.map((spec) => (
              <PersonaCard key={spec.which} spec={spec} entry={data.texts[spec.which]} max={data.max || FALLBACK_MAX}
                value={edit[spec.which].draft} onValue={onValue} writable={writable} token={token}
                onSaved={onSaved} onReload={reloadOne} />
            ))}
          </div>
          {writable && (
            <div className="flex-[1_1_320px] min-w-0 flex flex-col gap-4">
              <TryIt token={token} personality={edit.personality.draft} myanmar={edit.myanmar.draft} />
            </div>
          )}
        </div>
      )}
    </div>
  );
};

export default KoToePwar;

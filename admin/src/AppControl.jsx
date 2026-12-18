import { useState, useEffect, useCallback, useMemo } from 'react';
import { RefreshCw, AlertTriangle, Save } from 'lucide-react';
import { apiRequest, errorMessage, canWrite } from './api';
import { ConfirmDialog } from './ui';
import { Badge, Button, Card, ErrorState, IconButton, PageHeader, Skeleton, cx, hintClass, labelClass, textAreaClass } from './kit';
import Announcements from './Announcements';
import {
  MAX_MESSAGE, field, isoToLocalInput, localInputToIso, errorLines,
} from './appControlShared';
import { ErrorBox, NoticeBox, Counter, Toggle } from './AppControlParts';

const MAX_TESTERS = 50;
const STANDARD_MAINTENANCE = 'Toe Pwar is under maintenance. Please try again soon.';

// The sections of switches, in the order they appear.
const GROUPS = [
  { title: 'Ko Toe Pwar features', hint: 'AI features. Pausing one refuses new requests; saved reports, chat history and stored translations stay readable.', keys: ['chat', 'voice', 'receipts', 'budget_ideas', 'reports', 'custom_reports', 'translation'] },
  { title: 'Accounts', hint: 'Who can join.', keys: ['signups', 'free_trial'] },
  { title: 'Family', hint: 'Family books.', keys: ['family_new'] },
];

// ─── Draft <-> document ───────────────────────────────────────────────────────
const toDraft = (doc, keys) => ({
  switches: Object.fromEntries(keys.map((k) => {
    const s = doc.switches?.[k] ?? {};
    return [k, { paused: !!s.paused, en: s.message_en ?? '', my: s.message_my ?? '' }];
  })),
  maintenance: {
    on: !!doc.maintenance?.on,
    en: doc.maintenance?.message_en ?? '',
    my: doc.maintenance?.message_my ?? '',
    backBy: isoToLocalInput(doc.maintenance?.back_by),
    testers: (doc.maintenance?.testers ?? []).join('\n'),
  },
});

const parseTesters = (text) => text.split('\n').map((t) => t.trim()).filter(Boolean);

const toBody = (draft) => ({
  switches: Object.fromEntries(Object.entries(draft.switches).map(([k, s]) => [k, {
    paused: s.paused, message_en: s.en.trim(), message_my: s.my.trim(),
  }])),
  maintenance: {
    on: draft.maintenance.on,
    message_en: draft.maintenance.en.trim(),
    message_my: draft.maintenance.my.trim(),
    back_by: localInputToIso(draft.maintenance.backBy),
    testers: parseTesters(draft.maintenance.testers),
  },
});

const MessageFields = ({ idPrefix, en, my, onEn, onMy }) => (
  <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
    <div className="min-w-0">
      <label htmlFor={`${idPrefix}-en`} className={cx(labelClass, 'block mb-1.5')}>English message (optional)</label>
      <textarea id={`${idPrefix}-en`} lang="en" rows={2} value={en} onChange={(e) => onEn(e.target.value)} className={textAreaClass} />
      <Counter value={en} max={MAX_MESSAGE} />
    </div>
    <div className="min-w-0">
      <label htmlFor={`${idPrefix}-my`} className={cx(labelClass, 'block mb-1.5')}>Myanmar message (optional)</label>
      <textarea id={`${idPrefix}-my`} lang="my" rows={2} value={my} onChange={(e) => onMy(e.target.value)} className={textAreaClass} />
      <Counter value={my} max={MAX_MESSAGE} />
    </div>
  </div>
);

const Preview = ({ text }) => (
  <p className="m-0 mt-3 text-xs text-muted break-words">
    <span className="font-bold text-body">Users see: </span>{text}
  </p>
);

const SwitchRow = ({ name, id, value, onChange }) => {
  const standard = `Paused for now: ${name}. Please try again later.`;
  return (
    <div className="p-4 border-b border-line-soft last:border-b-0">
      <div className="flex items-center justify-between gap-4 mb-3">
        <div className="min-w-0">
          <div className="text-sm font-bold text-ink break-words">{name}</div>
          <div className="text-xs text-muted break-all">{id}</div>
        </div>
        <div className="flex items-center gap-3 flex-shrink-0">
          <Badge tone={value.paused ? 'gold' : 'grey'}>{value.paused ? 'Paused' : 'Running'}</Badge>
          <Toggle checked={value.paused} label={`Pause ${name}`} onChange={(paused) => onChange({ ...value, paused })} />
        </div>
      </div>
      <MessageFields idPrefix={`switch-${id}`} en={value.en} my={value.my}
        onEn={(en) => onChange({ ...value, en })} onMy={(my) => onChange({ ...value, my })} />
      <Preview text={value.en.trim() || standard} />
    </div>
  );
};
/** Problems the form can see before asking the server (the server's 422 stays the source of truth). */
const findProblems = (draft, nameOf) => {
  const out = [];
  for (const [k, s] of Object.entries(draft.switches)) {
    if (s.en.length > MAX_MESSAGE || s.my.length > MAX_MESSAGE) out.push(`${nameOf(k)}: messages can be at most ${MAX_MESSAGE} characters`);
  }
  const m = draft.maintenance;
  if (m.en.length > MAX_MESSAGE || m.my.length > MAX_MESSAGE) out.push(`Maintenance: messages can be at most ${MAX_MESSAGE} characters`);
  const testers = parseTesters(m.testers);
  if (testers.length > MAX_TESTERS) out.push(`Maintenance: at most ${MAX_TESTERS} testers`);
  const bad = testers.find((t) => !/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(t));
  if (bad) out.push(`Maintenance: "${bad}" is not a valid email address`);
  if (m.backBy && !localInputToIso(m.backBy)) out.push('Maintenance: the "back by" time is not valid');
  return out;
};

// ─── Page ─────────────────────────────────────────────────────────────────────
const AppControl = ({ token, adminRole }) => {
  const writable = canWrite(adminRole);
  const [saved, setSaved] = useState(null);       // the document from the server
  const [switches, setSwitches] = useState([]);   // [{key, name_en}]
  const [draft, setDraft] = useState(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState(null);   // { errors, notice }
  const [confirming, setConfirming] = useState(false);

  const keys = useMemo(() => switches.map((s) => s.key), [switches]);
  const nameOf = useCallback((k) => switches.find((s) => s.key === k)?.name_en ?? k, [switches]);

  const fetchSettings = useCallback(async () => {
    try {
      const data = await apiRequest('/api/admin/app-control', { token });
      setSwitches(data.switches);
      setSaved(data.settings);
      setDraft(toDraft(data.settings, data.switches.map((s) => s.key)));
      setLoadError(null);
    } catch (err) {
      setLoadError(errorMessage(err, 'Failed to load App control'));
    } finally {
      setLoading(false);
    }
  }, [token]);

  useEffect(() => {
    fetchSettings();
  }, [fetchSettings]);

  const reload = () => {
    setLoading(true);
    setMessage(null);
    fetchSettings();
  };

  const problems = useMemo(() => (draft ? findProblems(draft, nameOf) : []), [draft, nameOf]);
  const dirty = useMemo(
    () => !!(saved && draft) && JSON.stringify(draft) !== JSON.stringify(toDraft(saved, keys)),
    [saved, draft, keys],
  );

  const setSwitch = (key, value) => setDraft((d) => ({ ...d, switches: { ...d.switches, [key]: value } }));
  const setMaintenance = (patch) => setDraft((d) => ({ ...d, maintenance: { ...d.maintenance, ...patch } }));

  const doSave = async () => {
    setConfirming(false);
    setBusy(true);
    setMessage(null);
    try {
      const res = await apiRequest('/api/admin/app-control', { token, method: 'PUT', body: toBody(draft) });
      setSaved(res);
      setDraft(toDraft(res, keys));
      setMessage({ notice: 'Saved. The app picks up the change within about a minute.' });
    } catch (err) {
      setMessage({ errors: errorLines(err) });
    } finally {
      setBusy(false);
    }
  };

  // Maintenance turning on, or sign-ups getting paused, is the kind of change that locks people out: ask first.
  const needsConfirm = !!(saved && draft) && (
    (draft.maintenance.on && !saved.maintenance?.on)
    || (draft.switches.signups?.paused && !saved.switches?.signups?.paused)
  );
  const handleSave = () => (needsConfirm ? setConfirming(true) : doSave());

  if (loading && !draft) {
    return (
      <div className="flex flex-col gap-4 max-w-[1240px]" aria-busy="true">
        <Skeleton className="h-7 w-48" />
        <Skeleton className="h-44 w-full rounded-2xl" />
        <Skeleton className="h-64 w-full rounded-2xl" />
      </div>
    );
  }

  const testers = draft ? parseTesters(draft.maintenance.testers) : [];
  const turningMaintenanceOn = !!draft && draft.maintenance.on && !saved?.maintenance?.on;
  const pausingSignups = !!draft && draft.switches.signups?.paused && !saved?.switches?.signups?.paused;
  const testerText = testers.length ? `Only these testers can still get in: ${testers.join(', ')}.` : 'Nobody is listed as a tester, so nobody can get in.';

  return (
    <div className="animate-slideIn flex flex-col gap-6 max-w-[1240px]">
      <PageHeader
        group="App"
        title="App control"
        description={`Pause features, put the app into maintenance, and show announcements${writable ? '' : ' (read-only)'}`}
        actions={<IconButton label="Reload" icon={RefreshCw} onClick={reload} className={loading ? '[&>svg]:animate-spin' : ''} />}
      />

      {loadError && (
        <ErrorState title="Couldn't load this" text={loadError} onRetry={reload} />
      )}

      {draft && (
        <>
          <fieldset disabled={!writable || busy} className="border-0 p-0 m-0 min-w-0 flex flex-col gap-6">
            <Card title="Maintenance">
              <p className="m-0 -mt-2 text-[13px] text-muted">
                While on, everyone is told the app is under maintenance, except the testers listed here. This panel keeps working.
              </p>
              <div className="flex items-center justify-between gap-4">
                <div className="text-sm font-bold text-ink">Maintenance mode</div>
                <div className="flex items-center gap-3">
                  <Badge tone={draft.maintenance.on ? 'gold' : 'grey'}>{draft.maintenance.on ? 'On' : 'Off'}</Badge>
                  <Toggle checked={draft.maintenance.on} label="Maintenance mode" onChange={(on) => setMaintenance({ on })} />
                </div>
              </div>
              <div>
                <MessageFields idPrefix="maintenance" en={draft.maintenance.en} my={draft.maintenance.my}
                  onEn={(en) => setMaintenance({ en })} onMy={(my) => setMaintenance({ my })} />
                <Preview text={draft.maintenance.en.trim() || STANDARD_MAINTENANCE} />
              </div>
              <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
                <div className="min-w-0">
                  <label htmlFor="maintenance-back-by" className={cx(labelClass, 'block mb-1.5')}>Back by (optional, your local time)</label>
                  <input id="maintenance-back-by" type="datetime-local" value={draft.maintenance.backBy}
                    onChange={(e) => setMaintenance({ backBy: e.target.value })} className={`${field} h-10`} />
                </div>
                <div className="min-w-0">
                  <label htmlFor="maintenance-testers" className={cx(labelClass, 'block mb-1.5')}>Testers who can still get in (one email per line)</label>
                  <textarea id="maintenance-testers" rows={3} value={draft.maintenance.testers}
                    placeholder="you@example.com" onChange={(e) => setMaintenance({ testers: e.target.value })} className={textAreaClass} />
                  <div className={cx('text-xs mt-1', testers.length > MAX_TESTERS ? 'text-red' : 'text-muted')}>{testers.length}/{MAX_TESTERS} testers</div>
                </div>
              </div>
            </Card>

            <div>
              <h2 className="m-0 text-[17px] font-extrabold text-ink">Features</h2>
              <p className="m-0 mt-1 text-[13px] text-muted">
                Each switch pauses one thing for everyone. Leave a message empty to show the standard sentence.
              </p>
            </div>
            {GROUPS.map((group) => (
              <Card key={group.title} title={group.title} padded={false}>
                <p className="m-0 px-5 -mt-2 pb-3 text-[13px] text-muted">{group.hint}</p>
                <div className="border-t border-line-soft">
                  {group.keys.filter((k) => draft.switches[k]).map((k) => (
                    <SwitchRow key={k} id={k} name={nameOf(k)} value={draft.switches[k]} onChange={(v) => setSwitch(k, v)} />
                  ))}
                </div>
              </Card>
            ))}
          </fieldset>

          {writable && (
            <div className="flex flex-col gap-3">
              {problems.length > 0 && (
                <div className="px-4 py-3 bg-gold-container text-gold rounded-xl text-[13px] font-medium space-y-1">
                  {problems.map((p, i) => (
                    <div key={i} className="flex items-start gap-2 min-w-0">
                      <AlertTriangle size={15} aria-hidden="true" className="flex-shrink-0 mt-px" />
                      <span className="min-w-0 break-words">{p}</span>
                    </div>
                  ))}
                </div>
              )}
              <div className="flex flex-wrap items-center gap-3">
                <Button variant="primary" onClick={handleSave} disabled={busy || !dirty || problems.length > 0} busy={busy}
                  icon={Save}>
                  Save
                </Button>
                {dirty && !busy && <span className={hintClass}>Unsaved changes</span>}
              </div>
            </div>
          )}

          <ErrorBox lines={message?.errors} />
          <NoticeBox text={message?.notice} />

          <Announcements token={token} writable={writable} />
        </>
      )}
      {confirming && (
        <ConfirmDialog
          title={turningMaintenanceOn ? 'Turn maintenance on?' : 'Pause sign-ups?'}
          tone="warning"
          confirmLabel="Save"
          busy={busy}
          onCancel={() => setConfirming(false)}
          onConfirm={doSave}
          message={(
            <div className="space-y-2">
              {turningMaintenanceOn && <p>Everyone except the testers will see the maintenance message and be locked out of the app. {testerText}</p>}
              {pausingSignups && <p>New people will not be able to sign up until you resume sign-ups.</p>}
            </div>
          )}
        />
      )}
    </div>
  );
};

export default AppControl;

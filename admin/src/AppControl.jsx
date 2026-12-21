import { useState, useEffect, useCallback, useMemo, useRef } from 'react';
import { AlertTriangle, Check, Plus, ShieldAlert } from 'lucide-react';
import { getAppControl, updateAppControl, undoAppControlChange, errorMessage, canWrite } from './api';
import { ConfirmDialog, useNotify } from './ui';
import { Badge, Button, Card, ErrorState, PageHeader, ReloadButton, Skeleton, Switch, TextArea, TextField, UnsavedBar, cx, inputClass, labelClass, hintClass, textAreaClass } from './kit';
import Announcements from './Announcements';
import {
  MAX_MESSAGE, isoToLocalInput, localInputToIso, errorLines,
} from './appControlShared';
import {
  switchOn, pausedFromSwitch, SWITCH_HELP, describeChanges, changesSummary,
} from './appControlSwitches';
import { emailInitials } from './people';
import { fmtWhen } from './yangonTime';
import { ErrorBox } from './AppControlParts';
import SettingsChanges, { StaleNotice } from './SettingsChanges';
import {
  withBase, baseOf, undoUntil, undoErrorText, changedSinceSave,
} from './changesShared';

const MAX_TESTERS = 50;
const STANDARD_MAINTENANCE = 'Toe Pwar is under maintenance. Please try again soon.';
const EMAIL = /^[^@\s]+@[^@\s]+\.[^@\s]+$/;

// The sections of switches, in the order they appear.
const GROUPS = [
  { title: 'Ko Toe Pwar features', hint: 'Pausing one refuses new requests. Saved reports, chats and translations stay readable.', keys: ['chat', 'voice', 'receipts', 'budget_ideas', 'reports', 'custom_reports', 'translation'] },
  { title: 'Accounts', hint: 'Who can join.', keys: ['signups', 'free_trial'] },
  { title: 'Family', hint: 'Family books.', keys: ['family_new'] },
];

// ─── Draft <-> document ───────────────────────────────────────────────────────
// The draft keeps the server's `paused` flag as it is. Only the switch on screen shows the opposite (see
// appControlSwitches.js), so toBody sends the same values as before for the same real result.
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

const tooLong = (text) => (text.length > MAX_MESSAGE ? `At most ${MAX_MESSAGE} characters (now ${text.length})` : undefined);

const SwitchRow = ({ name, id, help, value, changed, onChange }) => {
  const standard = `Paused for now: ${name}. Please try again later.`;
  // A running feature keeps its pause message in a collapsed section (open when one is already stored).
  const [open, setOpen] = useState(!!(value.en || value.my));
  const fields = (
    <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
      <TextArea id={`switch-${id}-en`} aria-label={`${name}: English message`} lang="en" rows={2} value={value.en}
        placeholder={standard} error={tooLong(value.en)} onChange={(e) => onChange({ ...value, en: e.target.value })} />
      <TextArea id={`switch-${id}-my`} aria-label={`${name}: Myanmar message`} lang="my" rows={2} value={value.my}
        placeholder="Myanmar text" error={tooLong(value.my)} onChange={(e) => onChange({ ...value, my: e.target.value })} />
    </div>
  );
  return (
    <div className="py-3 border-b border-line-soft last:border-b-0">
      <div className="flex items-center gap-3.5">
        <div className="flex-1 min-w-0 flex flex-col gap-0.5">
          <span className="flex flex-wrap items-center gap-2 text-sm font-bold text-ink break-words">
            {name}
            {changed && <Badge tone="gold">Changed</Badge>}
          </span>
          {help && <span className="text-[13px] leading-[1.4] text-muted">{help}</span>}
        </div>
        <Switch checked={switchOn(value.paused)} label={name} onChange={(on) => onChange({ ...value, paused: pausedFromSwitch(on) })} />
      </div>
      {value.paused ? (
        <div className="flex flex-col gap-2.5 p-3 mt-2.5 rounded-xl bg-page border border-line-soft">
          <span className="text-xs font-bold text-body">What people see while it&rsquo;s paused (optional)</span>
          {fields}
        </div>
      ) : (
        <details open={open} onToggle={(e) => setOpen(e.currentTarget.open)} className="mt-2">
          <summary className="cursor-pointer text-xs font-bold text-jade">Message while paused (optional)</summary>
          <div className="pt-2">{fields}</div>
        </details>
      )}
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
  const bad = testers.find((t) => !EMAIL.test(t));
  if (bad) out.push(`Maintenance: "${bad}" is not a valid email address`);
  if (m.backBy && !localInputToIso(m.backBy)) out.push('Maintenance: the "back by" time is not valid');
  return out;
};

/** A read-only label and value (moderators); nothing is drawn for an empty value. */
const ReadLine = ({ label, value, lang }) => (value ? (
  <div className="min-w-0">
    <dt className="text-xs font-bold text-muted">{label}</dt>
    <dd lang={lang} className="m-0 text-body break-words whitespace-pre-wrap">{value}</dd>
  </div>
) : null);

const TesterChip =({ email }) => (
  <span className="inline-flex items-center gap-1.5 h-[30px] pl-2.5 pr-2.5 rounded-full bg-page border border-line text-[13px] font-semibold text-ink max-w-full">
    <span aria-hidden="true" className="flex-shrink-0 w-5 h-5 rounded-full bg-jade-container text-jade inline-flex items-center justify-center text-[11px] font-extrabold">{emailInitials(email)}</span>
    <span className="min-w-0 truncate">{email}</span>
  </span>
);

// ─── Page ─────────────────────────────────────────────────────────────────────
const AppControl = ({ token, adminRole }) => {
  const writable = canWrite(adminRole);
  const [saved, setSaved] = useState(null);       // the document from the server
  const [switches, setSwitches] = useState([]);   // [{key, name_en}]
  const [draft, setDraft] = useState(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState(null);   // { errors, stale }
  const [base, setBase] = useState(null);         // head_change_id of the answer the values on screen came from
  const [changesKey, setChangesKey] = useState(0); // bumped to reload the Changes card
  const [announcementsKey, setAnnouncementsKey] = useState(0); // bumped to reload the announcements after an undo
  const notify = useNotify();
  const [confirming, setConfirming] = useState(false);
  const [addingTester, setAddingTester] = useState(false);
  const [newTester, setNewTester] = useState('');
  const [testerError, setTesterError] = useState(null);

  const keys = useMemo(() => switches.map((s) => s.key), [switches]);
  const nameOf = useCallback((k) => switches.find((s) => s.key === k)?.name_en ?? k, [switches]);

  const fetchSettings = useCallback(async () => {
    try {
      const data = await getAppControl(token);
      setSwitches(data.switches);
      setSaved(data.settings);
      setBase(baseOf(data));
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
    setChangesKey((k) => k + 1);
  };

  const savedDraft = useMemo(() => (saved ? toDraft(saved, keys) : null), [saved, keys]);
  const problems = useMemo(() => (draft ? findProblems(draft, nameOf) : []), [draft, nameOf]);
  const changes = useMemo(() => describeChanges(savedDraft, draft, nameOf), [savedDraft, draft, nameOf]);
  const dirty = useMemo(
    () => !!(savedDraft && draft) && JSON.stringify(draft) !== JSON.stringify(savedDraft),
    [savedDraft, draft],
  );

  const dirtyRef = useRef(false);   // for the Undo on a toast, which outlives the render that made it
  dirtyRef.current = dirty;

  const setSwitch = (key, value) => setDraft((d) => ({ ...d, switches: { ...d.switches, [key]: value } }));
  const setMaintenance = (patch) => setDraft((d) => ({ ...d, maintenance: { ...d.maintenance, ...patch } }));

  const discard = () => {
    setDraft(toDraft(saved, keys));
    setMessage(null);
    setAddingTester(false);
    setNewTester('');
    setTesterError(null);
  };

  const addTester = () => {
    const email = newTester.trim();
    if (!EMAIL.test(email)) {
      setTesterError('Enter a valid email address.');
      return;
    }
    const current = parseTesters(draft.maintenance.testers);
    if (!current.some((t) => t.toLowerCase() === email.toLowerCase())) setMaintenance({ testers: [...current, email].join('\n') });
    setNewTester('');
    setTesterError(null);
    setAddingTester(false);
  };

  const doSave = async () => {
    setConfirming(false);
    setBusy(true);
    setMessage(null);
    try {
      // The base is always sent (null too): it is the head of the answer these values came from, so a page that is
      // out of date is refused, never merged.
      const res = await updateAppControl(token, withBase(toBody(draft), base));
      const { change_id: changeId, head_change_id: head, ...doc } = res;
      setSaved(doc);
      setDraft(toDraft(doc, keys));
      setBase(head ?? null);   // read under the lock, so it matches the values just saved
      setChangesKey((k) => k + 1);
      if (changeId) notify('success', 'Saved App control', { action: { label: 'Undo', onClick: () => undoSave(changeId) }, until: undoUntil() });
      else notify('info', 'Nothing was changed.');
    } catch (err) {
      const stale = changedSinceSave(err);
      setMessage(stale ? { errors: [stale], stale: true } : { errors: errorLines(err) });
    } finally {
      setBusy(false);
    }
  };

  // The Undo on the "Saved" toast: puts the change back, then shows what is true now (values, base and list).
  const undoSave = async (changeId) => {
    // Never replace a draft the person has started typing since the save.
    if (dirtyRef.current) {
      notify('info', 'Save or discard your edits first, then undo from the Changes card.');
      return;
    }
    try {
      await undoAppControlChange(token, changeId);
      setMessage(null);   // the values are fresh, so a "someone saved" notice no longer applies
      notify('success', 'Undone.');
    } catch (err) {
      notify('error', undoErrorText(err, { switchName: nameOf }));
    }
    fetchSettings();
    setChangesKey((k) => k + 1);
  };

  // Maintenance turning on, or sign-ups getting paused (the sign-ups switch turned off), locks people out: ask first.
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
  const maintenanceOn = !!draft && draft.maintenance.on;
  const turningMaintenanceOn = maintenanceOn && !saved?.maintenance?.on;
  const turningSignupsOff = !!draft && draft.switches.signups?.paused && !saved?.switches?.signups?.paused;
  const testerText = testers.length ? `Only these testers can still get in: ${testers.join(', ')}.` : 'Nobody is listed as a tester, so nobody can get in.';
  const backBy = draft?.maintenance.backBy ? fmtWhen(localInputToIso(draft.maintenance.backBy)) : '';
  const rowsOf = (group) => group.keys.filter((k) => draft.switches[k]).map((k) => (
    <SwitchRow key={k} id={k} name={nameOf(k)} help={SWITCH_HELP[k]} value={draft.switches[k]}
      changed={JSON.stringify(draft.switches[k]) !== JSON.stringify(savedDraft?.switches[k])}
      onChange={(v) => setSwitch(k, v)} />
  ));
  const groupCard = (group) => (
    <Card key={group.title} title={group.title} subtitle={group.hint} className="!gap-3">
      <div className="-mt-2.5">{rowsOf(group)}</div>
    </Card>
  );

  return (
    <div className="animate-slideIn flex flex-col gap-6 max-w-[1240px]">
      <PageHeader
        group="App"
        title="App control"
        description="Switch parts of the app on and off, show a banner, or close the app for maintenance. The app picks up changes within about a minute."
        actions={<ReloadButton onClick={reload} loading={loading} />}
      />

      {loadError && (
        <ErrorState title="Couldn't load this" text={loadError} onRetry={reload} />
      )}

      {draft && !writable && (
        <>
          <Card>
            <div className="flex items-center gap-3.5 min-w-0">
              <span aria-hidden="true" className={cx('w-10 h-10 rounded-xl flex-shrink-0 inline-flex items-center justify-center', maintenanceOn ? 'bg-gold-container text-gold' : 'bg-jade-container text-jade')}>
                {maintenanceOn ? <ShieldAlert size={20} /> : <Check size={20} />}
              </span>
              <div className="flex flex-col gap-0.5 min-w-0">
                <h2 className="m-0 text-base font-bold text-ink">{maintenanceOn ? 'Maintenance mode is on' : 'Maintenance mode is off'}</h2>
                <p className="m-0 text-[13px] font-medium text-muted">{maintenanceOn ? 'Everyone except the testers is told the app is under maintenance.' : 'Everyone can use the app.'}</p>
              </div>
            </div>
            <details className="border-t border-line-soft pt-3.5">
              <summary className="cursor-pointer text-[13px] font-bold text-jade">Message and testers</summary>
              <dl className="m-0 pt-3 flex flex-col gap-2.5 text-sm">
                <ReadLine label="English message" value={draft.maintenance.en} lang="en" />
                <ReadLine label="Myanmar message" value={draft.maintenance.my} lang="my" />
                <ReadLine label="Back by" value={draft.maintenance.backBy ? `${fmtWhen(localInputToIso(draft.maintenance.backBy))} (Yangon time)` : ''} />
                <ReadLine label="Testers who can still get in" value={testers.join(', ')} />
              </dl>
            </details>
          </Card>
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4 items-start">
            {GROUPS.map((group) => (
              <Card key={group.title} title={group.title} className="!gap-3">
                <ul className="list-none m-0 p-0 -mt-2.5">
                  {group.keys.filter((k) => draft.switches[k]).map((k) => (
                    <li key={k} className="py-3 border-b border-line-soft last:border-b-0 text-sm">
                      <div className="flex items-center justify-between gap-3">
                        <span className="font-bold text-ink">{nameOf(k)}</span>
                        <span className="font-semibold text-body">{switchOn(draft.switches[k].paused) ? 'On' : 'Off'}</span>
                      </div>
                      {(draft.switches[k].en || draft.switches[k].my) && (
                        <dl className="m-0 mt-2 flex flex-col gap-1 text-[13px]">
                          <ReadLine label="Message while paused, English" value={draft.switches[k].en} lang="en" />
                          <ReadLine label="Message while paused, Myanmar" value={draft.switches[k].my} lang="my" />
                        </dl>
                      )}
                    </li>
                  ))}
                </ul>
              </Card>
            ))}
          </div>
          <Announcements token={token} writable={false} reloadKey={announcementsKey} />
        </>
      )}

      {draft && writable && (
        <>
          {dirty && (
            <UnsavedBar summary={changesSummary(changes)} onDiscard={discard} onSave={handleSave} busy={busy} disabled={problems.length > 0} />
          )}
          {message?.stale
            ? <StaleNotice text={message.errors[0]} onReload={reload} />
            : <ErrorBox lines={message?.errors} />}
          {writable && problems.length > 0 && (
            <div className="px-4 py-3 bg-gold-container text-gold rounded-xl text-[13px] font-medium space-y-1">
              {problems.map((p, i) => (
                <div key={i} className="flex items-start gap-2 min-w-0">
                  <AlertTriangle size={15} aria-hidden="true" className="flex-shrink-0 mt-px" />
                  <span className="min-w-0 break-words">{p}</span>
                </div>
              ))}
            </div>
          )}

          <fieldset disabled={!writable || busy} className="border-0 p-0 m-0 min-w-0 flex flex-col gap-6">
            <Card>
              <div className="flex items-center gap-3.5 min-w-0">
                <span aria-hidden="true" className={cx('w-10 h-10 rounded-xl flex-shrink-0 inline-flex items-center justify-center', maintenanceOn ? 'bg-gold-container text-gold' : 'bg-jade-container text-jade')}>
                  {maintenanceOn ? <ShieldAlert size={20} /> : <Check size={20} />}
                </span>
                <div className="flex flex-col gap-0.5 min-w-0 flex-1">
                  <h2 className="m-0 text-base font-bold text-ink break-words">{maintenanceOn ? 'Maintenance mode is on' : 'Maintenance mode is off'}</h2>
                  <p className="m-0 text-[13px] font-medium leading-normal text-muted">
                    {maintenanceOn
                      ? 'Everyone except the testers is told the app is under maintenance. This panel keeps working.'
                      : 'Everyone can use the app. Turn it on to show a message and keep people out while you work.'}
                  </p>
                </div>
                <Switch checked={maintenanceOn} label="Maintenance mode" onChange={(on) => setMaintenance({ on })} />
              </div>
              <details className="border-t border-line-soft pt-3.5">
                <summary className="cursor-pointer text-[13px] font-bold text-jade">{maintenanceOn ? 'Message and testers' : 'Message and testers for next time'}</summary>
                <div className="flex flex-col gap-3.5 pt-3.5">
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                    <TextArea id="maintenance-en" label="English message (optional)" lang="en" rows={2} value={draft.maintenance.en}
                      placeholder={STANDARD_MAINTENANCE} error={tooLong(draft.maintenance.en)} onChange={(e) => setMaintenance({ en: e.target.value })} />
                    <TextArea id="maintenance-my" label="Myanmar message (optional)" lang="my" rows={2} value={draft.maintenance.my}
                      error={tooLong(draft.maintenance.my)} onChange={(e) => setMaintenance({ my: e.target.value })} />
                  </div>
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                    <div className="flex flex-col gap-1.5 min-w-0">
                      <label htmlFor="maintenance-back-by" className={labelClass}>Back by (optional)</label>
                      <input id="maintenance-back-by" type="datetime-local" value={draft.maintenance.backBy}
                        onChange={(e) => setMaintenance({ backBy: e.target.value })} className={inputClass} />
                      <span className={hintClass}>Your local time</span>
                    </div>
                    <div className="flex flex-col gap-1.5 min-w-0">
                      <label htmlFor="maintenance-testers" className={labelClass}>Testers who can still get in</label>
                      <textarea id="maintenance-testers" rows={3} value={draft.maintenance.testers}
                        placeholder="you@example.com" onChange={(e) => setMaintenance({ testers: e.target.value })} className={textAreaClass} />
                      <span className={cx(hintClass, testers.length > MAX_TESTERS && '!text-red')}>One email per line ({testers.length}/{MAX_TESTERS})</span>
                    </div>
                  </div>
                </div>
              </details>
            </Card>

            <div className="grid grid-cols-1 lg:grid-cols-2 gap-4 items-start">
              {groupCard(GROUPS[0])}
              <div className="flex flex-col gap-4 min-w-0">
                {GROUPS.slice(1).map(groupCard)}
              </div>
            </div>

            <Card
              title="Testers"
              subtitle="People who can still sign in during maintenance."
              actions={writable && !addingTester && (
                <Button size="sm" icon={Plus} onClick={() => setAddingTester(true)}>Add tester</Button>
              )}
            >
              {testers.length === 0
                ? <p className="m-0 text-sm text-muted">No testers yet. While maintenance is on, nobody can get in.</p>
                : <div className="flex flex-wrap items-center gap-2 min-w-0">{testers.map((t) => <TesterChip key={t} email={t} />)}</div>}
              {addingTester && (
                <div className="flex flex-wrap items-start gap-2">
                  <TextField id="new-tester" aria-label="Tester email" type="email" placeholder="you@example.com" value={newTester}
                    error={testerError} className="flex-1 min-w-[220px]"
                    onChange={(e) => { setNewTester(e.target.value); setTesterError(null); }}
                    onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); addTester(); } }} />
                  <Button variant="primary" onClick={addTester}>Add</Button>
                  <Button onClick={() => { setAddingTester(false); setNewTester(''); setTesterError(null); }}>Cancel</Button>
                </div>
              )}
              {changes.includes('Testers') && (
                <p className="m-0 text-[13px] font-medium leading-normal text-muted">The tester list changes when you save.</p>
              )}
            </Card>
          </fieldset>

          <Announcements token={token} writable={writable} reloadKey={announcementsKey} onChanged={() => setChangesKey((k) => k + 1)} />
        </>
      )}

      {draft && (
        <SettingsChanges
          token={token}
          area="app_control"
          writable={writable}
          reloadKey={changesKey}
          nameOf={nameOf}
          locked={dirty}
          onUndone={(change) => {
            // An announcement change touches only the announcements: the switches and maintenance draft stay as they are.
            if (change?.area === 'announcements') { setAnnouncementsKey((k) => k + 1); return; }
            setMessage(null);
            fetchSettings();
          }}
        />
      )}
      {confirming && (
        <ConfirmDialog
          title={turningMaintenanceOn && turningSignupsOff ? 'Turn maintenance on and sign-ups off?' : turningMaintenanceOn ? 'Turn maintenance on?' : 'Turn off sign-ups?'}
          tone="warning"
          confirmLabel={turningMaintenanceOn && turningSignupsOff ? 'Save changes' : turningMaintenanceOn ? 'Turn maintenance on' : 'Turn off sign-ups'}
          busy={busy}
          onCancel={() => setConfirming(false)}
          onConfirm={doSave}
          message={(
            <div className="space-y-2">
              {turningMaintenanceOn && (
                <>
                  <p>Everyone except the testers will see the maintenance message and be locked out of the app. {testerText}</p>
                  <p><span className="font-bold text-ink">People will see: </span>{draft.maintenance.en.trim() || STANDARD_MAINTENANCE}</p>
                  {backBy && <p>Back by {backBy} (Yangon time)</p>}
                </>
              )}
              {turningSignupsOff && <p>New people will not be able to sign up until you turn sign-ups back on. People who already have an account are not affected.</p>}
            </div>
          )}
        />
      )}
    </div>
  );
};

export default AppControl;

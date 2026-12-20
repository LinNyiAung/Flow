import { useEffect, useRef, useState } from 'react';
import { Bell, BellRing, CheckCircle2, Eye, Send } from 'lucide-react';
import {
  errorMessage, getAlerts, saveAlerts, saveMyAlertChoices, sendTestAlert,
} from './api';
import { actionErrorMessage } from './refusals';
import { fmtWhen } from './yangonTime';
import {
  alertChangeCount, alertDraft, alertPatch, eventLine, eventState, moneyInNote, recipientsText, startsMoneyToTelegram,
  telegramInfo, testResultText, testResultTone, timeChoices, timeLabel,
} from './alertsShared';
import { ConfirmDialog } from './ui';
import SummaryPreview from './SummaryPreview';
import {
  Badge, Button, Card, DataTable, EmptyState, ErrorState, NoteBar, PageHeader, ReloadButton, SelectField, Skeleton,
  Switch, UnsavedBar,
} from './kit';

const EMAIL_FAILING_NOTE = "Goes by Telegram only: email is what's broken";
const STATE_BADGE = {
  open: { tone: 'red', text: 'Open' },
  fixed: { tone: 'jade', text: 'Fixed' },
  ended: { tone: 'grey', text: 'Ended' },   // closed without a "Fixed" message (its day ended, its alert was switched off)
  sent: { tone: 'grey', text: 'Sent' },
};
const TEST_TONE_CLASS = { ok: 'text-jade', warn: 'text-gold', bad: 'text-red' };

/** One "label  switch" line. */
const SwitchLine = ({ label, hint, checked, onChange, disabled, busy }) => (
  <div className="flex items-center justify-between gap-4 py-2.5 border-b border-line-soft last:border-b-0">
    <div className="min-w-0 flex flex-col">
      <span className="text-sm font-semibold text-ink break-words">{label}</span>
      {hint && <span className="text-[13px] text-muted break-words">{hint}</span>}
    </div>
    <Switch label={label} checked={checked} onChange={onChange} disabled={disabled || busy} />
  </div>
);

const LoadingPage = () => (
  <div aria-busy="true" aria-label="Loading alerts" className="flex flex-col gap-6">
    {Array.from({ length: 3 }, (_, i) => (
      <div key={i} className="bg-card border border-line rounded-2xl p-5 flex flex-col gap-3">
        <Skeleton className="h-5 w-40" />
        <Skeleton className="h-4 w-3/4" />
        <Skeleton className="h-4 w-1/2" />
      </div>
    ))}
  </div>
);

/** A list of alert events (open problems or recent alerts), or the empty sentence. */
const EventList = ({ events, empty, label }) => {
  if (events.length === 0) return <div className="px-5 pb-5"><EmptyState icon={Bell} title={empty} /></div>;
  const now = new Date();
  return (
    <ul aria-label={label} className="list-none m-0 p-0 flex flex-col">
      {events.map((e) => {
        const st = STATE_BADGE[eventState(e)];
        return (
          <li key={e.id} className="flex flex-wrap items-center gap-x-4 gap-y-2 px-5 py-3 border-b border-line-soft last:border-b-0">
            <span className="flex-1 basis-[240px] min-w-0 text-sm text-ink break-words">{eventLine(e, now)}</span>
            <Badge tone={st.tone}>{st.text}</Badge>
          </li>
        );
      })}
    </ul>
  );
};

/**
 * Alerts & summary (super admin only; the parent mounts it only for them): where alerts go, which alerts are on, the
 * morning summary, a test alert, and the open and recent alerts. Rules and summary are edited as one draft and saved
 * together (only what changed is sent); the two "Email me" switches belong to the signed-in admin and save at once.
 */
const Alerts = ({ token, adminEmail }) => {
  const [reloadKey, setReloadKey] = useState(0);
  const [state, setState] = useState({ key: null, data: null, error: null });
  const loading = state.key !== reloadKey;
  const [draft, setDraft] = useState(null);       // null = nothing edited
  const [saving, setSaving] = useState(false);
  const savingRef = useRef(false);
  const [saveError, setSaveError] = useState(null);
  const [saved, setSaved] = useState(false);
  const [confirmMoney, setConfirmMoney] = useState(false);
  const [myBusy, setMyBusy] = useState(null);     // 'alert_email' | 'summary_email' while one is saving
  const myRef = useRef(false);
  const [myError, setMyError] = useState(null);
  const [testing, setTesting] = useState(false);
  const testingRef = useRef(false);
  const [testResult, setTestResult] = useState(null);   // { tone, text }
  const [previewing, setPreviewing] = useState(false);

  useEffect(() => {
    const ctl = new AbortController();
    getAlerts(token, ctl.signal)
      .then((res) => setState({ key: reloadKey, data: res, error: null }))
      .catch((err) => {
        if (ctl.signal.aborted) return;
        console.error(err);
        setState((s) => ({ key: reloadKey, data: s.data, error: errorMessage(err, 'Failed to load the alert settings') }));
      });
    return () => ctl.abort();
  }, [token, reloadKey]);

  const reload = () => setReloadKey((k) => k + 1);
  const server = state.data;
  const firstLoad = loading && !server;
  const current = server ? (draft || alertDraft(server)) : null;
  const changeCount = server ? alertChangeCount(server, current) : 0;
  const tg = telegramInfo(server?.channels?.telegram);
  const emailConfigured = !!server?.channels?.email?.configured;

  const edit = (change) => {
    if (!current) return;
    setDraft(change(current));
    setSaveError(null);
    setSaved(false);
  };
  const setRule = (id, field, value) =>
    edit((d) => ({ ...d, rules: d.rules.map((r) => (r.id === id ? { ...r, [field]: value } : r)) }));
  const setSummary = (field, value) => edit((d) => ({ ...d, summary: { ...d.summary, [field]: value } }));
  const toggleInclude = (id, on) =>
    edit((d) => {
      const rest = d.summary.include.filter((i) => i !== id);
      return { ...d, summary: { ...d.summary, include: on ? [...rest, id] : rest } };
    });

  const doSave = async () => {
    if (savingRef.current || !server) return;
    const patch = alertPatch(server, current);
    if (Object.keys(patch).length === 0) { setDraft(null); setConfirmMoney(false); return; }
    savingRef.current = true;
    setSaving(true);
    setSaveError(null);
    try {
      const res = await saveAlerts(token, patch);
      setState((s) => ({ ...s, data: res }));
      setDraft(null);
      setSaved(true);
    } catch (err) {
      console.error(err);
      setSaveError(actionErrorMessage(err, 'Could not save the alert settings'));
    } finally {
      savingRef.current = false;
      setSaving(false);
      setConfirmMoney(false);
    }
  };

  const save = () => {
    // Money in sends revenue figures to Telegram (a third party), so ask before any save that starts sending it there:
    // Money in ticked, the summary's Telegram switch turned on, or the summary turned on (ruling R22).
    if (startsMoneyToTelegram(server, current, tg.on)) setConfirmMoney(true);
    else doSave();
  };

  const toggleMine = async (key, value) => {
    if (myRef.current) return;
    myRef.current = true;
    setMyBusy(key);
    setMyError(null);
    try {
      const me = await saveMyAlertChoices(token, { [key]: value });
      setState((s) => (s.data ? { ...s, data: { ...s.data, me } } : s));
      reload();   // who else gets the email may have changed
    } catch (err) {
      console.error(err);
      setMyError(actionErrorMessage(err, 'Could not save your choice'));
    } finally {
      myRef.current = false;
      setMyBusy(null);
    }
  };

  const runTest = async () => {
    if (testingRef.current) return;
    testingRef.current = true;
    setTesting(true);
    setTestResult(null);
    try {
      const res = await sendTestAlert(token);
      setTestResult({ tone: testResultTone(res), text: testResultText(res) });
    } catch (err) {
      console.error(err);
      setTestResult({ tone: 'bad', text: actionErrorMessage(err, 'Could not send the test alert') });
    } finally {
      testingRef.current = false;
      setTesting(false);
      reload();   // Telegram's last message may have changed
    }
  };

  const rows = server
    ? server.rules.map((r) => ({ ...r, ...(current.rules.find((c) => c.id === r.id) || {}) }))
    : [];
  const alertTo = recipientsText(server?.channels?.email?.alert_recipients, adminEmail);
  const summaryTo = recipientsText(server?.channels?.email?.summary_recipients, adminEmail);
  const options = Array.isArray(server?.include_options) ? server.include_options : [];

  // One rule's switch for `field` ('on' | 'telegram' | 'email'); the email switch of a rule that can't go by email is off and locked.
  const ruleSwitch = (r, field) => {
    const locked = field === 'email' && r.email_allowed === false;
    return (
      <Switch
        label={`${r.title}: ${field === 'on' ? 'on' : field === 'telegram' ? 'Telegram' : 'email'}`}
        checked={locked ? false : r[field]}
        onChange={(v) => setRule(r.id, field, v)}
        disabled={saving || locked}
        title={locked ? EMAIL_FAILING_NOTE : undefined}
      />
    );
  };

  return (
    <div className="animate-slideIn flex flex-col gap-6">
      <PageHeader
        group="Owner"
        title="Alerts & summary"
        description="Get told when something breaks, and a short summary each morning, on Telegram or email. Only super admins see this page."
        actions={<ReloadButton onClick={reload} loading={loading} />}
      />

      {state.error && <ErrorState title={state.error} onRetry={reload} />}

      {firstLoad ? (
        <LoadingPage />
      ) : !server ? null : (
        <>
          {changeCount > 0 && (
            <UnsavedBar
              summary={`${changeCount} unsaved ${changeCount === 1 ? 'change' : 'changes'}`}
              onDiscard={() => { setDraft(null); setSaveError(null); }}
              onSave={save}
              saveLabel="Save"
              busy={saving}
            />
          )}
          {saveError && <div role="alert" className="text-sm font-semibold text-red break-words">{saveError}</div>}
          {saved && changeCount === 0 && (
            <div role="status" className="text-sm font-semibold text-jade flex items-center gap-1.5">
              <CheckCircle2 size={15} aria-hidden="true" /> Saved
            </div>
          )}

          <Card title="Where alerts go" subtitle="Telegram goes to one chat. Email goes only to super admins who ask for it, each for themselves.">
            <div className="flex flex-col gap-2">
              <div className="flex flex-wrap items-center gap-2">
                <Badge tone={tg.on ? 'jade' : 'grey'}>{tg.on ? 'Telegram on' : 'Telegram off'}</Badge>
                {tg.on && server.channels.telegram.last_sent_at && (
                  <span className="text-[13px] text-muted">Last message sent {fmtWhen(server.channels.telegram.last_sent_at)}</span>
                )}
              </div>
              <p className="m-0 text-sm text-body break-words">{tg.text}</p>
              {tg.problem && <NoteBar tone="gold">{tg.problem}</NoteBar>}
              {!emailConfigured && (
                <NoteBar tone="gold">Email sending is not set up on the server, so email alerts cannot go out. See Server health.</NoteBar>
              )}
            </div>

            <div className="flex flex-col">
              <SwitchLine
                label="Email me alerts"
                hint="Only you. Other super admins choose for themselves."
                checked={!!server.me?.alert_email}
                onChange={(v) => toggleMine('alert_email', v)}
                busy={myBusy !== null}
              />
              <SwitchLine
                label="Email me the daily summary"
                checked={!!server.me?.summary_email}
                onChange={(v) => toggleMine('summary_email', v)}
                busy={myBusy !== null}
              />
            </div>
            {myError && <div role="alert" className="text-sm font-semibold text-red break-words">{myError}</div>}
            <dl className="m-0 flex flex-col gap-1 text-sm">
              <div className="flex flex-wrap gap-x-2"><dt className="text-muted font-semibold">Alert emails go to:</dt><dd className="m-0 text-ink font-semibold break-words">{alertTo}</dd></div>
              <div className="flex flex-wrap gap-x-2"><dt className="text-muted font-semibold">Summary emails go to:</dt><dd className="m-0 text-ink font-semibold break-words">{summaryTo}</dd></div>
            </dl>

            <div className="flex flex-wrap items-center gap-3">
              <Button icon={Send} busy={testing} onClick={runTest}>Send a test alert</Button>
              {testResult && (
                <span role="status" className={`min-w-0 text-sm font-semibold break-words ${TEST_TONE_CLASS[testResult.tone]}`}>{testResult.text}</span>
              )}
            </div>
          </Card>

          <Card padded={false} title="Alerts" subtitle="Which problems tell you, and where. A problem is sent once, then again every 6 hours while it lasts, and once more when it is fixed.">
            <div className="hidden md:block">
              <DataTable minWidth={720} aria-label="Alerts">
                <thead>
                  <tr><th>When</th><th>On</th><th>Telegram</th><th>Email</th></tr>
                </thead>
                <tbody>
                  {rows.map((r) => (
                    <tr key={r.id}>
                      <td className="min-w-[260px]">
                        <b className="block text-ink break-words">{r.title}</b>
                        <span className="block text-[13px] text-muted break-words">{r.when}</span>
                      </td>
                      <td>{ruleSwitch(r, 'on')}</td>
                      <td>{ruleSwitch(r, 'telegram')}</td>
                      <td>
                        <div className="flex flex-col gap-1 items-start">
                          {ruleSwitch(r, 'email')}
                          {r.email_allowed === false && <span className="text-xs text-muted max-w-[180px]">{EMAIL_FAILING_NOTE}</span>}
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </DataTable>
            </div>
            <ul className="md:hidden list-none m-0 p-0 flex flex-col">
              {rows.map((r) => (
                <li key={r.id} className="px-5 py-3.5 border-b border-line-soft last:border-b-0 flex flex-col gap-2.5">
                  <div className="min-w-0">
                    <b className="block text-sm text-ink break-words">{r.title}</b>
                    <span className="block text-[13px] text-muted break-words">{r.when}</span>
                  </div>
                  <div className="grid grid-cols-3 gap-2 text-center text-xs font-semibold text-muted">
                    <span>On</span><span>Telegram</span><span>Email</span>
                    <span className="flex justify-center">{ruleSwitch(r, 'on')}</span>
                    <span className="flex justify-center">{ruleSwitch(r, 'telegram')}</span>
                    <span className="flex justify-center">{ruleSwitch(r, 'email')}</span>
                  </div>
                  {r.email_allowed === false && <span className="text-xs text-muted">{EMAIL_FAILING_NOTE}</span>}
                </li>
              ))}
            </ul>
          </Card>

          <Card
            title="Daily summary"
            subtitle="A short morning message: what needs you today, and yesterday's figures. Times are Yangon time."
            actions={<Button size="sm" icon={Eye} onClick={() => setPreviewing(true)}>See an example</Button>}
          >
            <div className="flex flex-col">
              <SwitchLine label="Send the daily summary" checked={current.summary.on} onChange={(v) => setSummary('on', v)} disabled={saving} />
              <SwitchLine label="Send it to Telegram" checked={current.summary.telegram} onChange={(v) => setSummary('telegram', v)} disabled={saving} />
              <SwitchLine
                label="Send it by email"
                hint="Only to super admins who ticked Email me the daily summary."
                checked={current.summary.email}
                onChange={(v) => setSummary('email', v)}
                disabled={saving}
              />
            </div>
            <div className="max-w-[260px]">
              <SelectField
                label="Send at"
                hint="Yangon time. If the server was down then, it goes out at the next check."
                value={current.summary.time}
                onChange={(e) => setSummary('time', e.target.value)}
                disabled={saving}
              >
                {timeChoices(current.summary.time).map((t) => <option key={t} value={t}>{timeLabel(t)}</option>)}
              </SelectField>
            </div>
            <fieldset className="m-0 p-0 border-0 min-w-0 flex flex-col gap-2">
              <legend className="p-0 mb-1 text-[13px] font-semibold text-muted">Include</legend>
              {options.map((o) => (
                <label key={o.id} className="flex items-start gap-2.5 text-sm text-ink cursor-pointer">
                  <input
                    type="checkbox"
                    className="w-4 h-4 mt-0.5 flex-shrink-0 accent-jade-fill"
                    checked={current.summary.include.includes(o.id)}
                    onChange={(e) => toggleInclude(o.id, e.target.checked)}
                    disabled={saving}
                  />
                  <span className="min-w-0 flex flex-col">
                    <span className="font-semibold break-words">{o.label}</span>
                    {o.id === 'money_in' && (
                      <span className="text-[13px] text-muted break-words">{moneyInNote(tg.on)}</span>
                    )}
                  </span>
                </label>
              ))}
            </fieldset>
          </Card>

          <Card padded={false} title="Open problems" subtitle="Alerts that were sent and have not been fixed yet.">
            <EventList events={server.open_alerts || []} empty="No open problems." label="Open problems" />
          </Card>

          <Card padded={false} title="Recent alerts" subtitle="The last 30 alerts the server sent.">
            <EventList events={server.recent || []} empty="No alerts yet." label="Recent alerts" />
          </Card>

          <p className="m-0 text-[13px] text-muted flex items-start gap-2">
            <BellRing size={16} aria-hidden="true" className="flex-shrink-0 mt-0.5" />
            <span className="min-w-0 break-words">
              Alerts come from the server itself, so nobody is told if the whole server stops. An outside uptime check is needed for that.
            </span>
          </p>
        </>
      )}

      {previewing && <SummaryPreview token={token} onClose={() => setPreviewing(false)} />}
      {confirmMoney && (
        <ConfirmDialog
          title="Send money figures to Telegram?"
          message="With these settings each daily summary sends Money in (yesterday's payments in Ks) to the Telegram chat. Telegram is a service outside Toe Pwar."
          confirmLabel="Save and send it"
          tone="warning"
          busy={saving}
          onCancel={() => setConfirmMoney(false)}
          onConfirm={doSave}
        />
      )}
    </div>
  );
};

export default Alerts;

import { useState, useEffect, useCallback, useMemo } from 'react';
import { RefreshCw, AlertCircle, CheckCircle } from 'lucide-react';
import { getTunables, getCurrencies, updateTunables, errorMessage, canWrite, ApiError } from './api';
import { ConfirmDialog } from './ui';
import { Button, Card, ErrorState, PageHeader, Skeleton, UnsavedBar } from './kit';
import TunableField from './TunableField';
import { toDraft, parseDraft, sameSetting, formatValue, symbolsOf } from './tunablesShared';

const GROUP_ORDER = ['Trial and plans', 'Reminders', 'Unusual spending', 'Family', 'Job times'];
const GROUP_NOTES = {
  'Unusual spending': 'What counts as a large expense or an unusual week. Amounts are minimums in each currency.',
  'Job times': 'In each person\'s own time. A change applies today if that time hasn\'t passed yet; nothing runs twice in a day.',
};

const detailOf = (err) => (err instanceof ApiError && err.detail && typeof err.detail === 'object' && !Array.isArray(err.detail)
  ? err.detail : null);

const Tunables = ({ token, adminRole }) => {
  const writable = canWrite(adminRole);
  const [settings, setSettings] = useState([]);
  const [version, setVersion] = useState(0);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState(null);
  const [drafts, setDrafts] = useState({});        // key -> the form state of a setting the person touched
  const [serverErrors, setServerErrors] = useState({}); // key -> message from a 422
  const [conflict, setConflict] = useState(null);  // { message, reloaded }
  const [saveError, setSaveError] = useState(null);
  const [saved, setSaved] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy] = useState(false);
  const [reloading, setReloading] = useState(false);
  const [symbols, setSymbols] = useState({});     // code -> sign from the currency list, for the units of amounts
  const [showServer, setShowServer] = useState(false); // after a Reload with edits: show the server's values beside them

  const fetchAll = useCallback(async () => {
    try {
      const data = await getTunables(token);
      setSettings(data.settings);
      setVersion(data.version);
      setLoadError(null);
      return null;
    } catch (err) {
      const msg = errorMessage(err, 'Failed to load the settings');
      setLoadError(msg);
      return msg;
    } finally {
      setLoading(false);
    }
  }, [token]);

  useEffect(() => {
    fetchAll();
  }, [fetchAll]);

  // The currency signs only name the units; if the list can't be read the units show the codes.
  useEffect(() => {
    let alive = true;
    getCurrencies().then((r) => { if (alive) setSymbols(symbolsOf(r.items)); }).catch(() => { /* units fall back to codes */ });
    return () => { alive = false; };
  }, []);

  // One entry per setting: what the box holds, what it parses to, whether it is edited or differs from the default.
  const rows = useMemo(() => settings.map((s) => {
    const draft = s.key in drafts ? drafts[s.key] : toDraft(s, s.value);
    const parsed = parseDraft(s, draft);
    const edited = s.key in drafts && (!!parsed.error || !sameSetting(s, parsed.value, s.value));
    const current = parsed.error ? s.value : parsed.value;
    return { s, draft, parsed, edited, changed: !sameSetting(s, current, s.default), current };
  }), [settings, drafts]);

  const edits = rows.filter((r) => r.edited);
  const hasLocalError = edits.some((r) => r.parsed.error);

  const groups = useMemo(() => {
    const names = [...GROUP_ORDER, ...rows.map((r) => r.s.group).filter((g) => !GROUP_ORDER.includes(g))];
    return [...new Set(names)].map((name) => ({ name, items: rows.filter((r) => r.s.group === name) }))
      .filter((g) => g.items.length > 0);
  }, [rows]);

  const setDraft = (key, value) => {
    setDrafts((d) => ({ ...d, [key]: value }));
    setServerErrors((e) => {
      // the cross-field rule ties these two: a message under either one is stale once either is edited
      const gone = key === 'trial_days' || key === 'ends_soon_days' ? ['trial_days', 'ends_soon_days'] : [key];
      if (!gone.some((k) => k in e)) return e;
      return Object.fromEntries(Object.entries(e).filter(([k]) => !gone.includes(k)));
    });
    setSaveError(null);
    setSaved(false);
  };

  const save = async () => {
    setBusy(true);
    setSaveError(null);
    setServerErrors({});
    try {
      const values = Object.fromEntries(edits.map((r) => [r.s.key, r.parsed.value]));
      const data = await updateTunables(token, { values, version });
      setSettings(data.settings);
      setVersion(data.version);
      // A fresh read returns the merged values (the server merges them into the save response too); if it fails the
      // save response stays, so a blank box still shows the default it fell back to.
      try {
        const fresh = await getTunables(token);
        setSettings(fresh.settings);
        setVersion(fresh.version);
      } catch { /* the saved response stays; a reload shows the merged values */ }
      setDrafts({});
      setConflict(null);
      setShowServer(false);
      setSaved(true);
    } catch (err) {
      const d = detailOf(err);
      if (err instanceof ApiError && err.status === 409) {
        setConflict({ message: d?.message || err.message, reloaded: false });
      } else if (err instanceof ApiError && err.status === 422 && d?.errors) {
        setServerErrors(d.errors);
        setSaveError('Some values were not accepted. Fix them below and save again.');
      } else {
        setSaveError(errorMessage(err, 'Could not save the settings'));
      }
    } finally {
      setConfirming(false);
      setBusy(false);
    }
  };

  // After a conflict: refetch the server's values and version; the edited boxes keep their typing.
  const reload = async () => {
    setReloading(true);
    const failed = await fetchAll();
    setReloading(false);
    if (failed) setSaveError(failed);
    else {
      setSaveError(null);
      setServerErrors({});
      setShowServer(true);
      setConflict((c) => (c ? { ...c, reloaded: true } : c));
    }
    return !failed;   // false: the server's values could not be read, so nothing changed
  };

  const reloadAll = async () => {
    setLoading(true);
    const failed = await fetchAll();
    if (!failed) setShowServer(true);
  };

  if (loading && settings.length === 0) {
    return (
      <div aria-busy="true" aria-label="Loading settings" className="flex flex-col gap-4">
        <Skeleton className="h-8 w-40" />
        <Skeleton className="h-64 w-full" />
      </div>
    );
  }

  // What the server holds that differs from the default (typed-but-unsaved edits are not counted).
  const changedCount = settings.filter((s) => !sameSetting(s, s.value, s.default)).length;

  const discard = async () => {
    // After a conflict the version is stale: refetch it before the edits go, so the next save is not refused again.
    // If that refetch fails, the edits and the conflict notice stay (the error shows) so nothing is thrown away half done.
    if (conflict && !conflict.reloaded && !(await reload())) return;
    setConflict(null);
    setDrafts({});
    setServerErrors({});
    setSaveError(null);
    setShowServer(false);
  };

  return (
    <div className="animate-slideIn flex flex-col gap-6">
      <PageHeader
        group="App"
        title="Numbers &amp; times"
        description={`${settings.length ? `The ${settings.length} numbers` : 'The numbers'} the app runs on: trial length, reminder days, unusual-spending rules, invite length and job times. Each one is checked against its allowed range before it saves.`}
      />

      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <p className="m-0 text-[13px] font-semibold text-body min-w-0">
          {changedCount === 0 ? 'Nothing changed from the default' : `${changedCount} changed from the default`}
          <span className="font-medium text-muted"> · Changes apply within a minute.</span>
        </p>
        <span className="flex-1" />
        {saved && edits.length === 0 && (
          <span className="text-sm text-jade font-semibold flex items-center gap-1.5"><CheckCircle size={15} aria-hidden="true" /> Saved</span>
        )}
        <Button size="sm" icon={RefreshCw} onClick={reloadAll} className={loading ? '[&>svg]:animate-spin' : ''}>Reload</Button>
      </div>

      {loadError && <ErrorState title={loadError} onRetry={reloadAll} />}

      {writable && edits.length > 0 && (
        <UnsavedBar
          summary={`${edits.length} unsaved ${edits.length === 1 ? 'change' : 'changes'}`}
          onDiscard={discard}
          onSave={() => setConfirming(true)}
          saveLabel="Save"
          busy={busy}
          disabled={hasLocalError}
        />
      )}

      {saveError && (
        <div role="alert" className="text-sm text-red flex items-center gap-1.5 min-w-0">
          <AlertCircle size={15} aria-hidden="true" className="flex-shrink-0" /> <span className="break-words">{saveError}</span>
        </div>
      )}

      {conflict && (
        <div role="alert" className="px-4 py-3.5 bg-gold-container text-gold rounded-[14px] flex flex-col md:flex-row items-start md:items-center gap-3">
          <AlertCircle size={20} aria-hidden="true" className="flex-shrink-0" />
          <div className="flex-1 min-w-0 text-sm font-medium">
            {conflict.reloaded
              ? 'Reloaded. Your edits are kept; the server\'s values are shown beside them. Check them and save again.'
              : conflict.message}
          </div>
          {!conflict.reloaded && (
            <Button size="sm" icon={RefreshCw} onClick={reload} disabled={reloading}
              className={reloading ? '[&>svg]:animate-spin' : ''}>
              Reload
            </Button>
          )}
        </div>
      )}
      {groups.map((g) => (
        <Card key={g.name} title={g.name} subtitle={GROUP_NOTES[g.name]} padded={false}>
          <div>
            {g.items.map((r) => (
              <TunableField key={r.s.key} setting={r.s} draft={r.draft} disabled={!writable || busy} readOnly={!writable}
                onChange={(v) => setDraft(r.s.key, v)} symbols={symbols}
                error={(r.s.key in drafts && r.parsed.error) || serverErrors[r.s.key] || null}
                serverNow={showServer && r.edited ? formatValue(r.s, r.s.value, symbols) : null}
                changed={r.changed} canReset={writable && r.changed}
                onUseDefault={() => setDraft(r.s.key, toDraft(r.s, r.s.default))} />
            ))}
          </div>
        </Card>
      ))}

      {confirming && (
        <ConfirmDialog
          title="Save these changes?"
          confirmLabel="Save"
          tone="warning"
          busy={busy}
          onCancel={() => setConfirming(false)}
          onConfirm={save}
          message={(
            <ul className="space-y-1.5">
              {edits.map((r) => (
                <li key={r.s.key} className="break-words">
                  <span className="font-bold text-ink">{r.s.label}:</span>{' '}
                  {formatValue(r.s, r.s.value, symbols)} <span className="text-muted">&rarr;</span> {formatValue(r.s, r.parsed.value, symbols)}
                </li>
              ))}
            </ul>
          )}
        />
      )}
    </div>
  );
};

export default Tunables;

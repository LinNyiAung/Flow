import { useState, useEffect, useCallback, useMemo } from 'react';
import { RefreshCw, AlertCircle, Save, CheckCircle } from 'lucide-react';
import { getTunables, updateTunables, errorMessage, canWrite, ApiError } from './api';
import { ConfirmDialog } from './ui';
import { Button, Card, ErrorState, IconButton, PageHeader, Skeleton } from './kit';
import TunableField from './TunableField';
import { toDraft, parseDraft, sameSetting, formatValue } from './tunablesShared';

const GROUP_ORDER = ['Trial and plans', 'Reminders', 'Unusual spending', 'Family', 'Job times'];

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
      // The save response can carry only the stored overrides (a blank currency left out); a fresh read returns the
      // merged values, so a blank box shows the default it fell back to and nothing stays "unsaved".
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

  return (
    <div className="animate-slideIn flex flex-col gap-6">
      <PageHeader
        group="App"
        title="Numbers &amp; times"
        description={`Trial length, reminder days, unusual-spending bars and job times${writable ? '' : ' (read-only)'}. Changes apply within a minute.`}
        actions={<IconButton label="Reload" icon={RefreshCw} onClick={reloadAll} className={loading ? '[&>svg]:animate-spin' : ''} />}
      />

      {loadError && <ErrorState title={loadError} onRetry={reloadAll} />}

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
        <Card key={g.name} title={g.name} padded={false}>
          <div>
            {g.items.map((r) => (
              <TunableField key={r.s.key} setting={r.s} draft={r.draft} disabled={!writable || busy}
                onChange={(v) => setDraft(r.s.key, v)}
                error={(r.s.key in drafts && r.parsed.error) || serverErrors[r.s.key] || null}
                serverNow={showServer && r.edited ? formatValue(r.s, r.s.value) : null}
                changed={r.changed} canReset={writable && r.changed}
                onUseDefault={() => setDraft(r.s.key, toDraft(r.s, r.s.default))} />
            ))}
          </div>
        </Card>
      ))}

      {writable && settings.length > 0 && (
        <div className="flex flex-wrap items-center gap-3">
          <Button variant="primary" icon={Save} busy={busy} onClick={() => setConfirming(true)}
            disabled={edits.length === 0 || hasLocalError}>
            Save
          </Button>
          {edits.length > 0 && !busy && <span className="text-sm text-muted">{edits.length} unsaved {edits.length === 1 ? 'change' : 'changes'}</span>}
          {saved && edits.length === 0 && (
            <span className="text-sm text-jade font-semibold flex items-center gap-1.5"><CheckCircle size={15} aria-hidden="true" /> Saved</span>
          )}
          {saveError && (
            <span role="alert" className="text-sm text-red flex items-center gap-1.5 min-w-0">
              <AlertCircle size={15} aria-hidden="true" className="flex-shrink-0" /> <span className="break-words">{saveError}</span>
            </span>
          )}
        </div>
      )}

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
                  {formatValue(r.s, r.s.value)} <span className="text-muted">&rarr;</span> {formatValue(r.s, r.parsed.value)}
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

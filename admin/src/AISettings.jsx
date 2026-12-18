import { useState, useEffect, useCallback } from 'react';
import {
  AlertCircle, CheckCircle, AlertTriangle, ArrowUp, ArrowDown, ArrowRight, Plus, X, Play, Pencil, Eye, Save, RotateCcw,
} from 'lucide-react';
import {
  errorMessage, formatErrorDetail, canWrite, ApiError,
  getAISettings, updateAISetting, resetAISetting, getAIStatus, testAIProvider,
} from './api';
import { Badge, Button, Card, DataTable, ErrorState, IconButton, Modal, PageHeader, ReloadButton, SelectField, Skeleton, TextField, cx } from './kit';
import { useConfirm } from './ui';
import { fmtAgo, fmtTime, fmtWhen } from './yangonTime';
import { mainCount, mainCountText, failingBanners, effectiveChain } from './aiProvidersShared';

const STATUS_REFRESH_MS = 30000;
const OTHER = '__other__';

const PROVIDER_LABELS = { openai: 'OpenAI', gemini: 'Gemini', claude: 'Claude' };
const SOURCE_LABELS = { panel: 'Admin panel', server: 'Server setting', default: 'Built-in' };
const SOURCE_TONES = { panel: 'blue', server: 'gold', default: 'grey' };

const providerLabel = (p) => PROVIDER_LABELS[p] ?? String(p);
const targetText = (t) => `${providerLabel(t.provider)} ${t.model}`;

// ─── Draft helpers ────────────────────────────────────────────────────────────
const toDraftTarget = (t, knownModels) => ({
  provider: t.provider,
  model: t.model,
  other: !(knownModels[t.provider] ?? []).includes(t.model),
});

const toDraft = (row, knownModels) => {
  const eff = row.effective;
  return {
    main: toDraftTarget(eff.main, knownModels),
    mode: eff.backups == null ? 'default' : eff.backups.length === 0 ? 'none' : 'custom',
    backups: (eff.backups ?? []).map((b) => toDraftTarget(b, knownModels)),
  };
};

/** The model to pick when the provider of a target changes: the first one the feature offers for it. */
const suggestModel = (provider, knownModels) => (knownModels[provider] ?? [])[0] ?? '';

const toBody = (draft) => ({
  main: { provider: draft.main.provider, model: draft.main.model.trim() },
  backups: draft.mode === 'default' ? null
    : draft.mode === 'none' ? []
      : draft.backups.map((b) => ({ provider: b.provider, model: b.model.trim() })),
});

const dupKey = (t) => `${t.provider}:${t.model.trim()}`;

/** First provider:model pair that is already listed twice (main + custom backups), or null. */
const findDuplicate = (draft) => {
  const list = draft.mode === 'custom' ? [draft.main, ...draft.backups] : [draft.main];
  const seen = new Set();
  for (const t of list) {
    const k = dupKey(t);
    if (t.model.trim() && seen.has(k)) return k;
    seen.add(k);
  }
  return null;
};

/** 422 detail: a list of strings (semantic checks) or of pydantic error dicts. One readable line each. */
const errorLines = (err) => {
  if (err instanceof ApiError && err.status === 422) {
    const d = err.detail;
    if (Array.isArray(d)) {
      const lines = d.map((x) => formatErrorDetail([x], '')).filter(Boolean);
      if (lines.length) return lines;
    }
    return [formatErrorDetail(d, err.message)];
  }
  return [errorMessage(err, 'Request failed')];
};

// ─── Provider status table ────────────────────────────────────────────────────
const STATE_DOT = { working: 'bg-jade', failing: 'bg-red', cooling: 'bg-gold' };

const StateCell = ({ p }) => {
  if (!p) return <span className="text-muted">No status yet</span>;
  const word = p.state === 'working' ? 'Working'
    : p.state === 'failing' ? 'Failing'
      : p.state === 'cooling' ? `Cooling${p.cooling_until ? ` until ${fmtTime(p.cooling_until)}` : ''}`
        : 'Unused';
  return (
    <span className={cx('inline-flex items-center gap-1.5 font-semibold', p.state === 'failing' ? 'text-red' : 'text-ink')}>
      <span aria-hidden="true" className={cx('w-2 h-2 rounded-full flex-shrink-0', STATE_DOT[p.state] || 'bg-muted')} />
      {word}
    </span>
  );
};

const ProviderRows = ({ provider, status, mains, writable, testing, testResult, onTest }) => {
  const configured = provider.configured;
  const colSpan = writable ? 6 : 5;
  return (
    <>
      <tr>
        <td>
          <div className="flex flex-col gap-0.5">
            <span className="flex flex-wrap items-center gap-2 font-bold text-ink">
              {providerLabel(provider.id)}
              <Badge tone={configured ? 'jade' : 'red'}>{configured ? 'Configured' : 'Not configured'}</Badge>
            </span>
            <span className="text-xs text-muted">{mainCountText(mains)}</span>
          </div>
        </td>
        <td><StateCell p={status} /></td>
        <td>
          {status?.last_success_at ? (
            <div className="flex flex-col leading-tight">
              <span>{fmtAgo(status.last_success_at)}</span>
              <span className="text-[11px] text-muted">{fmtWhen(status.last_success_at)}</span>
            </div>
          ) : 'Never'}
        </td>
        <td>{status ? (status.backup_answers_24h ?? 0) : '—'}</td>
        <td>
          {status?.cooling_models?.length > 0 ? (
            <ul className="list-none m-0 p-0 flex flex-col gap-1">
              {status.cooling_models.map((m) => (
                <li key={m.model} className="text-xs text-gold break-all">{m.model} until {fmtTime(m.until)}</li>
              ))}
            </ul>
          ) : 'None'}
        </td>
        {writable && (
          <td>
            <div className="flex flex-col items-end gap-1">
              <Button size="sm" icon={testing ? undefined : Play} busy={testing} onClick={() => onTest(provider.id)}
                disabled={!configured} title={configured ? undefined : 'No API key configured on the server'}>
                Test
              </Button>
              {testResult && (
                <span className={cx('text-xs text-right break-words max-w-[220px]', testResult.ok ? 'text-jade' : 'text-red-deep')}>
                  {testResult.ok ? 'Test succeeded.' : `Test failed: ${testResult.error}`}
                </span>
              )}
            </div>
          </td>
        )}
      </tr>
      {status?.last_error && (
        <tr>
          <td colSpan={colSpan} className="!py-2 bg-red-container text-red-deep text-xs">
            <span className="font-bold">Last error{status.last_error_at ? ` · ${fmtWhen(status.last_error_at)}` : ''}: </span>
            <span className="break-words">{status.last_error}</span>
          </td>
        </tr>
      )}
    </>
  );
};

// ─── Feature editing ──────────────────────────────────────────────────────────
// `knownModels` is the feature's own list ({provider: [models]}), so each picker offers only models that feature can use.
const TargetEditor = ({ target, onChange, allowed, knownModels, configured, label }) => {
  const models = knownModels[target.provider] ?? [];
  const onProvider = (provider) => {
    const model = suggestModel(provider, knownModels);
    onChange({ provider, model, other: false });
  };
  const onModelSelect = (value) => {
    if (value === OTHER) onChange({ ...target, other: true });
    else onChange({ ...target, model: value, other: false });
  };
  return (
    <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 min-w-0">
      <SelectField
        aria-label={`${label.text} provider`}
        value={target.provider}
        onChange={(e) => onProvider(e.target.value)}
        className="self-start"
      >
        {allowed.map((p) => (
          <option key={p} value={p}>{providerLabel(p)}{configured[p] === false ? ' (no API key)' : ''}</option>
        ))}
      </SelectField>
      <div className="min-w-0 flex flex-col gap-2">
        <SelectField
          aria-label={`${label.text} model`}
          value={target.other ? OTHER : target.model}
          onChange={(e) => onModelSelect(e.target.value)}
        >
          {models.map((m) => <option key={m} value={m}>{m}</option>)}
          <option value={OTHER}>Other…</option>
        </SelectField>
        {target.other && (
          <TextField
            type="text"
            aria-label={`${label.text} model name`}
            value={target.model}
            maxLength={100}
            placeholder="model name"
            onChange={(e) => onChange({ ...target, model: e.target.value })}
          />
        )}
      </div>
    </div>
  );
};

const SectionLabel = ({ children }) => <div className="text-xs font-extrabold text-muted uppercase tracking-[0.04em] mb-2">{children}</div>;

/**
 * The editor of one feature in a pop-up. Its draft lives here, so closing the pop-up is the only thing that drops
 * it; a moderator gets the same fields, read-only. Closing it by any route (Close, X, Escape, backdrop) asks first
 * when the writer has an unsaved change.
 */
const FeatureEditor = ({ row, providers, knownModels, writable, busy, message, onSave, onReset, onClose }) => {
  const [draft, setDraft] = useState(() => toDraft(row, knownModels));
  const allowed = row.allowed;
  const configured = Object.fromEntries(providers.map((p) => [p.id, p.configured]));
  const fieldsetDisabled = !writable || busy;

  const setMain = (main) => setDraft((d) => ({ ...d, main }));
  // Choosing "Custom" starts from the default backups, so the admin edits a list instead of building one.
  const setMode = (mode) => setDraft((d) => {
    if (mode === 'custom' && d.mode !== 'custom' && d.backups.length === 0) {
      const start = row.default_chain
        .filter((t) => allowed.includes(t.provider))
        .map((t) => toDraftTarget(t, knownModels));
      return { ...d, mode, backups: start };
    }
    return { ...d, mode };
  });
  const setBackup = (i, t) => setDraft((d) => ({ ...d, backups: d.backups.map((b, j) => (j === i ? t : b)) }));
  const removeBackup = (i) => setDraft((d) => ({ ...d, backups: d.backups.filter((_, j) => j !== i) }));
  const moveBackup = (i, delta) => setDraft((d) => {
    const j = i + delta;
    if (j < 0 || j >= d.backups.length) return d;
    const next = [...d.backups];
    [next[i], next[j]] = [next[j], next[i]];
    return { ...d, backups: next };
  });

  // Add a backup that is not already listed (the server's 422 stays the source of truth).
  const addBackup = () => setDraft((d) => {
    const used = [d.main, ...d.backups];
    const taken = new Set(used.map(dupKey));
    const usedProviders = new Set(used.map((t) => t.provider));
    // Prefer a provider that is not in the list yet, then any free pair.
    for (const onlyNew of [true, false]) {
      for (const p of allowed) {
        if (onlyNew && usedProviders.has(p)) continue;
        const models = knownModels[p] ?? [];
        for (const m of models) {
          if (!taken.has(`${p}:${m}`)) {
            return { ...d, backups: [...d.backups, { provider: p, model: m, other: false }] };
          }
        }
      }
    }
    return d;
  });

  const duplicate = findDuplicate(draft);
  const mainModelMissing = !draft.main.model.trim();
  const backupModelMissing = draft.mode === 'custom' && draft.backups.some((b) => !b.model.trim());
  const canSave = !duplicate && !mainModelMissing && !backupModelMissing;

  const eff = row.effective;
  const sourceKey = SOURCE_LABELS[eff.source] ? eff.source : 'default';
  const defaultText = row.default_chain.length
    ? row.default_chain.map(targetText).join(' → ')
    : 'no other configured provider';
  const mainChanged = draft.main.provider !== eff.main.provider;

  const modeOptions = [
    { id: 'default', label: `Default (${defaultText})` },
    { id: 'none', label: 'No backups' },
    { id: 'custom', label: 'Custom' },
  ];

  // A writer with an edited chain is asked before Close, X, Escape or a backdrop click throws it away.
  const dirty = writable && JSON.stringify(toBody(draft)) !== JSON.stringify(toBody(toDraft(row, knownModels)));
  const askConfirm = useConfirm();
  const requestClose = async () => {
    if (!dirty) { onClose(); return; }
    const ok = await askConfirm({
      title: 'Discard your changes?',
      message: `You have unsaved changes to ${row.label}.`,
      confirmLabel: 'Discard',
      cancelLabel: 'Keep editing',
      tone: 'danger',
    });
    if (ok) onClose();
  };

  const footer = (
    <>
      <Button variant="ghost" onClick={requestClose}>Close</Button>
      {writable && (
        <>
          <Button
            icon={RotateCcw}
            onClick={() => onReset(row.key)}
            disabled={busy || row.panel == null}
            title={row.panel == null ? 'No admin-panel setting to remove' : undefined}
          >
            Use server setting
          </Button>
          <Button
            variant="primary"
            icon={Save}
            busy={busy}
            onClick={() => onSave(row.key, toBody(draft))}
            disabled={!canSave}
          >
            Save
          </Button>
        </>
      )}
    </>
  );

  return (
    <Modal title={writable ? `Edit ${row.label}` : row.label} onClose={requestClose} footer={footer} size="md">
      <div className="flex flex-wrap items-center gap-2 text-xs text-muted">
        <span title="Where the setting in force comes from"><Badge tone={SOURCE_TONES[sourceKey]}>{SOURCE_LABELS[sourceKey]}</Badge></span>
        <span className="break-all">{row.key}</span>
      </div>

      <fieldset disabled={fieldsetDisabled} className="min-w-0 flex flex-col gap-4 border-0 p-0 m-0">
        <div>
          <SectionLabel>Main</SectionLabel>
          <TargetEditor
            target={draft.main}
            onChange={setMain}
            allowed={allowed}
            knownModels={knownModels}
            configured={configured}
            label={{ text: `${row.label} main` }}
          />
        </div>

        <div>
          <SectionLabel>Backups</SectionLabel>
          <SelectField
            aria-label={`${row.label} backups`}
            value={draft.mode}
            onChange={(e) => setMode(e.target.value)}
          >
            {modeOptions.map((o) => <option key={o.id} value={o.id}>{o.label}</option>)}
          </SelectField>
          {draft.mode === 'default' && mainChanged && (
            <p className="text-xs text-muted mt-1.5 mb-0">Shown for the saved main provider; it is worked out again when you save.</p>
          )}

          {draft.mode === 'custom' && (
            <div className="mt-3 flex flex-col gap-3">
              {draft.backups.length === 0 && <p className="m-0 text-xs text-muted">No backups yet. Add one below.</p>}
              {draft.backups.map((b, i) => (
                <div key={i} className="p-3 bg-page border border-line-soft rounded-xl min-w-0">
                  <div className="flex items-center justify-between gap-2 mb-2">
                    <span className="text-xs font-bold text-body">Backup {i + 1}</span>
                    {writable && (
                      <div className="flex items-center gap-1.5">
                        <IconButton size="sm" label="Move up" icon={ArrowUp} onClick={() => moveBackup(i, -1)} disabled={busy || i === 0} />
                        <IconButton size="sm" label="Move down" icon={ArrowDown} onClick={() => moveBackup(i, 1)} disabled={busy || i === draft.backups.length - 1} />
                        <IconButton size="sm" label="Remove backup" icon={X} onClick={() => removeBackup(i)} disabled={busy} className="!text-red" />
                      </div>
                    )}
                  </div>
                  <TargetEditor
                    target={b}
                    onChange={(t) => setBackup(i, t)}
                    allowed={allowed}
                    knownModels={knownModels}
                    configured={configured}
                    label={{ text: `${row.label} backup ${i + 1}` }}
                  />
                </div>
              ))}
              {writable && (
                <div>
                  <Button size="sm" icon={Plus} onClick={addBackup} disabled={busy}>
                    Add backup
                  </Button>
                </div>
              )}
            </div>
          )}
        </div>
      </fieldset>

      {duplicate && (
        <p className="m-0 text-[13px] text-gold flex items-start gap-1.5">
          <AlertTriangle size={14} aria-hidden="true" className="flex-shrink-0 mt-0.5" />
          <span className="break-all">{duplicate} is listed twice. Each provider and model can appear once.</span>
        </p>
      )}

      {message?.errors?.length > 0 && (
        <div role="alert" className="p-3 bg-red-container text-red-deep rounded-xl text-[13px] flex flex-col gap-1">
          {message.errors.map((e, i) => (
            <div key={i} className="flex items-start gap-1.5 break-words min-w-0">
              <AlertCircle size={14} aria-hidden="true" className="flex-shrink-0 mt-0.5 text-red" />
              <span className="min-w-0 break-words">{e}</span>
            </div>
          ))}
        </div>
      )}
      {message?.notice && (
        <div className="p-3 bg-jade-container text-jade rounded-xl text-[13px] font-semibold flex items-start gap-1.5">
          <CheckCircle size={14} aria-hidden="true" className="flex-shrink-0 mt-0.5" /> {message.notice}
        </div>
      )}
      {message?.warnings?.length > 0 && (
        <div className="p-3 bg-gold-container text-gold rounded-xl text-[13px] flex flex-col gap-1">
          {message.warnings.map((w, i) => (
            <div key={i} className="flex items-start gap-1.5 min-w-0">
              <AlertTriangle size={14} aria-hidden="true" className="flex-shrink-0 mt-0.5" />
              <span className="min-w-0 break-words">{w}</span>
            </div>
          ))}
        </div>
      )}
    </Modal>
  );
};

// ─── Features table ───────────────────────────────────────────────────────────
const ChainStep = ({ target, step }) => (
  <span className="inline-flex flex-col leading-tight">
    <span className="inline-flex items-center gap-1.5 font-semibold text-ink">
      {step != null && (
        <span className="inline-flex items-center justify-center w-[18px] h-[18px] rounded-full bg-line-soft text-[11px] font-bold text-body">{step}</span>
      )}
      {providerLabel(target.provider)}
    </span>
    <span className="text-[11px] text-muted break-all">{target.model}</span>
  </span>
);

const FeatureRow = ({ row, mainFailing, writable, onOpen }) => {
  const eff = row.effective;
  const sourceKey = SOURCE_LABELS[eff.source] ? eff.source : 'default';
  const { backups, isDefault } = effectiveChain(row);
  return (
    <tr>
      <td>
        <div className="flex flex-col gap-0.5">
          <span className="font-bold text-ink">{row.label}</span>
          <span className="text-[11px] font-medium text-muted break-all">{row.key}</span>
          {mainFailing && <span className="text-xs font-semibold text-red">Main is failing</span>}
        </div>
      </td>
      <td>
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
          <ChainStep target={eff.main} />
          {backups.length === 0 ? (
            <span className="text-xs text-muted">No backups</span>
          ) : backups.map((b, i) => (
            <span key={`${b.provider}:${b.model}`} className="inline-flex items-center gap-2">
              <ArrowRight size={14} aria-hidden="true" className="text-muted flex-shrink-0" />
              <ChainStep target={b} step={i + 1} />
            </span>
          ))}
          {isDefault && backups.length > 0 && <span className="text-xs text-muted">(default backups)</span>}
        </div>
      </td>
      <td><Badge tone={SOURCE_TONES[sourceKey]}>{SOURCE_LABELS[sourceKey]}</Badge></td>
      <td>
        <Button size="sm" icon={writable ? Pencil : Eye} onClick={() => onOpen(row.key)}>
          {writable ? 'Edit' : 'View'}<span className="sr-only"> {row.label}</span>
        </Button>
      </td>
    </tr>
  );
};

// ─── Page ─────────────────────────────────────────────────────────────────────
const AISettings = ({ token, adminRole }) => {
  const writable = canWrite(adminRole);
  const [config, setConfig] = useState(null);       // { providers, features }
  const [status, setStatus] = useState(null);       // { providers }
  const [loadError, setLoadError] = useState(null);
  const [statusError, setStatusError] = useState(null);
  const [loading, setLoading] = useState(true);
  const [busyFeature, setBusyFeature] = useState(null);
  const [messages, setMessages] = useState({});     // feature key -> { errors, warnings, notice }
  const [testing, setTesting] = useState(null);     // provider id
  const [testResults, setTestResults] = useState({});
  const [editingKey, setEditingKey] = useState(null);

  const loadStatus = useCallback(async () => {
    try {
      const s = await getAIStatus(token);
      setStatus(s);
      setStatusError(null);
    } catch (err) {
      setStatusError(errorMessage(err, 'Could not refresh the provider status'));
    }
  }, [token]);

  const fetchAll = useCallback(async () => {
    try {
      const [c, s] = await Promise.all([getAISettings(token), getAIStatus(token)]);
      setConfig(c);
      setStatus(s);
      setLoadError(null);
      setStatusError(null);
    } catch (err) {
      setLoadError(errorMessage(err, 'Failed to load the AI provider settings'));
    } finally {
      setLoading(false);
    }
  }, [token]);

  useEffect(() => {
    fetchAll();
  }, [fetchAll]);

  const loadAll = () => {
    setLoading(true);
    fetchAll();
  };

  // Status refreshes every 30 s while the page is open.
  useEffect(() => {
    const id = setInterval(loadStatus, STATUS_REFRESH_MS);
    return () => clearInterval(id);
  }, [loadStatus]);

  const replaceRow = (row) => setConfig((c) => (c ? { ...c, features: c.features.map((f) => (f.key === row.key ? { ...f, ...row } : f)) } : c));
  const setMessage = (key, m) => setMessages((all) => ({ ...all, [key]: m }));

  const handleSave = async (key, body) => {
    setBusyFeature(key);
    setMessage(key, null);
    try {
      const res = await updateAISetting(token, key, body);
      const { warnings, ...row } = res;
      replaceRow(row);
      setMessage(key, { notice: 'Saved.', warnings: Array.isArray(warnings) ? warnings : [] });
    } catch (err) {
      setMessage(key, { errors: errorLines(err) });
    } finally {
      setBusyFeature(null);
    }
  };

  const handleReset = async (key) => {
    setBusyFeature(key);
    setMessage(key, null);
    try {
      replaceRow(await resetAISetting(token, key));
      setMessage(key, { notice: 'Now using the server setting.' });
    } catch (err) {
      setMessage(key, { errors: errorLines(err) });
    } finally {
      setBusyFeature(null);
    }
  };

  const handleTest = async (provider) => {
    setTesting(provider);
    setTestResults((r) => ({ ...r, [provider]: null }));
    try {
      const res = await testAIProvider(token, provider);
      setTestResults((r) => ({ ...r, [provider]: res?.ok ? { ok: true } : { ok: false, error: res?.error || 'unknown error' } }));
    } catch (err) {
      setTestResults((r) => ({ ...r, [provider]: { ok: false, error: errorMessage(err, 'Request failed') } }));
    } finally {
      setTesting(null);
      loadStatus();
    }
  };

  const openEditor = (key) => {
    setMessage(key, null);
    setEditingKey(key);
  };

  if (loading && !config) {
    return (
      <div aria-busy="true" aria-label="Loading AI providers" className="flex flex-col gap-4">
        <Skeleton className="h-8 w-40" />
        <Skeleton className="h-64 w-full" />
      </div>
    );
  }

  const statusById = Object.fromEntries((status?.providers ?? []).map((p) => [p.id, p]));
  const features = config?.features ?? [];
  const banners = config ? failingBanners(config.providers, statusById, features, providerLabel) : [];
  const editingRow = editingKey ? features.find((f) => f.key === editingKey) : null;

  return (
    <div className="animate-slideIn flex flex-col gap-6">
      <PageHeader
        group="AI"
        title="AI providers"
        description={writable
          ? 'See which AI services are healthy, and choose which one answers each feature.'
          : 'See which AI services are healthy, and which one answers each feature.'}
      />

      {loadError && <ErrorState title={loadError} onRetry={loadAll} />}

      {config && (
        <>
          <Card
            padded={false}
            title="Provider status"
            subtitle={`Refreshed every 30 seconds while this page is open, from real requests.${writable ? ' Test sends one tiny request, which costs a fraction of a cent.' : ''}`}
            actions={<ReloadButton onClick={loadAll} loading={loading} />}
          >
            <div className="flex flex-col gap-3">
              {statusError && <div className="px-5 text-[13px] text-gold">{statusError}. Showing the last known status.</div>}
              {banners.map((b) => (
                <div key={b.id} role="status" className="mx-5 flex items-start gap-2.5 px-4 py-3 rounded-[14px] bg-red-container text-red-deep text-sm leading-normal">
                  <AlertTriangle size={18} aria-hidden="true" className="flex-shrink-0 mt-0.5 text-red" />
                  <div className="min-w-0 break-words"><b>{b.name} is failing.</b> {b.text}</div>
                </div>
              ))}
              <div className="border-t border-line">
                <DataTable minWidth={760} aria-label="Provider status">
                  <thead>
                    <tr>
                      <th scope="col">Provider</th>
                      <th scope="col">State</th>
                      <th scope="col">Last success</th>
                      <th scope="col">Backup answers (24 h)</th>
                      <th scope="col">Cooling models</th>
                      {writable && <th scope="col" className="text-right">Test</th>}
                    </tr>
                  </thead>
                  <tbody>
                    {config.providers.map((p) => (
                      <ProviderRows key={p.id} provider={p} status={statusById[p.id]} mains={mainCount(features, p.id)}
                        writable={writable} testing={testing === p.id} testResult={testResults[p.id]} onTest={handleTest} />
                    ))}
                  </tbody>
                </DataTable>
              </div>
            </div>
          </Card>

          <Card
            padded={false}
            title="Features"
            subtitle="Which provider answers each feature, and who steps in when it fails. Backups are tried in order; a provider with no API key on the server is skipped."
          >
            <div className="border-t border-line">
              <DataTable minWidth={680} aria-label="Features">
                <thead>
                  <tr>
                    <th scope="col">Feature</th>
                    <th scope="col">Main, then backups</th>
                    <th scope="col">Setting</th>
                    <th scope="col"><span className="sr-only">{writable ? 'Edit' : 'View'}</span></th>
                  </tr>
                </thead>
                <tbody>
                  {features.map((row) => (
                    <FeatureRow key={row.key} row={row} writable={writable} onOpen={openEditor}
                      mainFailing={statusById[row.effective.main.provider]?.state === 'failing'} />
                  ))}
                </tbody>
              </DataTable>
            </div>
          </Card>

          {editingRow && (
            <FeatureEditor
              // Start from the new values whenever the server's row changes (after a save or reset).
              key={`${editingRow.key}|${JSON.stringify(editingRow.effective)}`}
              row={editingRow}
              providers={config.providers}
              knownModels={editingRow.known_models ?? {}}
              writable={writable}
              busy={busyFeature === editingRow.key}
              message={messages[editingRow.key]}
              onSave={handleSave}
              onReset={handleReset}
              onClose={() => setEditingKey(null)}
            />
          )}
        </>
      )}
    </div>
  );
};

export default AISettings;

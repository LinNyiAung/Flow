import { useState, useEffect, useCallback } from 'react';
import {
  RefreshCw, AlertCircle, CheckCircle, AlertTriangle, ArrowUp, ArrowDown, Plus, X, Play, Save, RotateCcw,
} from 'lucide-react';
import {
  errorMessage, formatErrorDetail, canWrite, ApiError,
  getAISettings, updateAISetting, resetAISetting, getAIStatus, testAIProvider,
} from './api';
import { Badge, Button, Card, ErrorState, IconButton, PageHeader, SelectField, Skeleton, TextField, cx } from './kit';

const STATUS_REFRESH_MS = 30000;
const OTHER = '__other__';

const PROVIDER_LABELS = { openai: 'OpenAI', gemini: 'Gemini', claude: 'Claude' };
const SOURCE_LABELS = { panel: 'Admin panel', server: 'Server setting', default: 'Built-in' };
const SOURCE_TONES = { panel: 'blue', server: 'gold', default: 'grey' };

const providerLabel = (p) => PROVIDER_LABELS[p] ?? String(p);
const targetText = (t) => `${providerLabel(t.provider)} ${t.model}`;
const fmtTime = (iso) => new Date(iso).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
const fmtDateTime = (iso) => new Date(iso).toLocaleString();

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

// ─── Status cards ─────────────────────────────────────────────────────────────
const StateChip = ({ p }) => {
  switch (p.state) {
    case 'working':
      return <Badge tone="jade">working</Badge>;
    case 'failing':
      return <Badge tone="red">failing</Badge>;
    case 'cooling':
      return <Badge tone="gold">cooling{p.cooling_until ? ` until ${fmtTime(p.cooling_until)}` : ''}</Badge>;
    default:
      return <Badge tone="grey">unused</Badge>;
  }
};

const StatusCard = ({ provider, status, writable, testing, testResult, onTest }) => {
  const label = providerLabel(provider.id);
  const configured = provider.configured;
  return (
    <Card title={label} actions={<Badge tone={configured ? 'jade' : 'red'}>{configured ? 'Configured' : 'Not configured'}</Badge>}>
      {status ? (
        <div className="flex flex-col gap-3 text-sm">
          <div className="flex items-center justify-between gap-3">
            <span className="text-muted">State</span>
            <StateChip p={status} />
          </div>
          <div className="flex items-center justify-between gap-3">
            <span className="text-muted">Last success</span>
            <span className="text-body text-right">{status.last_success_at ? fmtDateTime(status.last_success_at) : 'never'}</span>
          </div>
          <div className="flex items-center justify-between gap-3">
            <span className="text-muted">Backup answers (24 h)</span>
            <span className="text-ink font-bold tabular-nums">{status.backup_answers_24h ?? 0}</span>
          </div>
          {status.cooling_models?.length > 0 && (
            <div>
              <div className="text-muted mb-1">Cooling models</div>
              <ul className="list-none m-0 p-0 flex flex-col gap-1">
                {status.cooling_models.map((m) => (
                  <li key={m.model} className="text-xs text-gold bg-gold-container rounded-lg px-2.5 py-1.5 break-all">
                    {m.model} until {fmtTime(m.until)}
                  </li>
                ))}
              </ul>
            </div>
          )}
          {status.last_error && (
            <div>
              <div className="text-muted mb-1">
                Last error{status.last_error_at ? <span> · {fmtDateTime(status.last_error_at)}</span> : null}
              </div>
              <div className="text-xs text-red-deep bg-red-container rounded-lg px-2.5 py-2 break-words">{status.last_error}</div>
            </div>
          )}
        </div>
      ) : (
        <div className="text-sm text-muted">No status yet</div>
      )}

      {writable && (
        <div className="pt-4 border-t border-line-soft flex flex-col gap-2">
          <Button
            icon={testing ? undefined : Play}
            busy={testing}
            onClick={() => onTest(provider.id)}
            disabled={!configured}
            title={configured ? undefined : 'No API key configured on the server'}
            className="w-full"
          >
            Test
          </Button>
          <p className="m-0 text-xs text-muted">sends one tiny request (costs a fraction of a cent)</p>
          {testResult && (
            <div className={cx('text-[13px] rounded-lg px-2.5 py-2 break-words',
              testResult.ok ? 'text-jade bg-jade-container' : 'text-red-deep bg-red-container')}>
              {testResult.ok ? 'Test succeeded.' : `Test failed: ${testResult.error}`}
            </div>
          )}
        </div>
      )}
    </Card>
  );
};

// ─── Feature rows ─────────────────────────────────────────────────────────────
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

const FeatureCard = ({ row, providers, knownModels, writable, busy, message, onSave, onReset }) => {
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

  return (
    <Card
      title={(
        <>
          {row.label}
          <span className="block text-xs font-medium text-muted break-all">{row.key}</span>
        </>
      )}
      actions={(
        <span title="Where the setting in force comes from">
          <Badge tone={SOURCE_TONES[sourceKey]}>{SOURCE_LABELS[sourceKey]}</Badge>
        </span>
      )}
    >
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

      {writable && (
        <div className="flex flex-wrap gap-2">
          <Button
            variant="primary"
            icon={Save}
            busy={busy}
            onClick={() => onSave(row.key, toBody(draft))}
            disabled={!canSave}
          >
            Save
          </Button>
          <Button
            icon={RotateCcw}
            onClick={() => onReset(row.key)}
            disabled={busy || row.panel == null}
            title={row.panel == null ? 'No admin-panel setting to remove' : undefined}
          >
            Use server setting
          </Button>
        </div>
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
    </Card>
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

  if (loading && !config) {
    return (
      <div aria-busy="true" aria-label="Loading AI providers" className="flex flex-col gap-4">
        <Skeleton className="h-8 w-40" />
        <Skeleton className="h-64 w-full" />
      </div>
    );
  }

  const statusById = Object.fromEntries((status?.providers ?? []).map((p) => [p.id, p]));

  return (
    <div className="animate-slideIn flex flex-col gap-6">
      <PageHeader
        group="AI"
        title="AI providers"
        description={writable
          ? 'Choose the provider and model for each AI feature, and watch how the providers are doing'
          : 'Which provider and model each AI feature uses, and how the providers are doing (read-only)'}
        actions={<IconButton label="Reload" icon={RefreshCw} onClick={loadAll} className={loading ? '[&>svg]:animate-spin' : ''} />}
      />

      {loadError && <ErrorState title={loadError} onRetry={loadAll} />}

      {config && (
        <>
          <div className="flex flex-col gap-3">
            <h2 className="m-0 text-lg font-extrabold text-ink">Provider status</h2>
            {statusError && <div className="text-[13px] text-gold">{statusError}. Showing the last known status.</div>}
            <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
              {config.providers.map((p) => (
                <StatusCard
                  key={p.id}
                  provider={p}
                  status={statusById[p.id]}
                  writable={writable}
                  testing={testing === p.id}
                  testResult={testResults[p.id]}
                  onTest={handleTest}
                />
              ))}
            </div>
          </div>

          <div className="flex flex-col gap-3">
            <div>
              <h2 className="m-0 mb-1 text-lg font-extrabold text-ink">Features</h2>
              <p className="m-0 text-sm text-muted">
                If the main provider fails, the backups are tried in order. A provider with no API key on the server is skipped.
              </p>
            </div>
            <div className="grid grid-cols-1 xl:grid-cols-2 gap-4 items-start">
              {config.features.map((row) => (
                <FeatureCard
                  // Start from the new values whenever the server's row changes (after a save or reset).
                  key={`${row.key}|${JSON.stringify(row.effective)}`}
                  row={row}
                  providers={config.providers}
                  knownModels={row.known_models ?? {}}
                  writable={writable}
                  busy={busyFeature === row.key}
                  message={messages[row.key]}
                  onSave={handleSave}
                  onReset={handleReset}
                />
              ))}
            </div>
          </div>
        </>
      )}
    </div>
  );
};

export default AISettings;

import { useEffect, useMemo, useState } from 'react';
import { Plus, Trash2 } from 'lucide-react';
import { createGroup, getAdminCurrencies, getGroupCount, previewGroup, updateGroup } from './api';
import { Badge, Button, IconButton, Modal, SelectField, Skeleton, TextField, cx } from './kit';
import {
  FIELD_DEFS, FIELD_ORDER, MAX_RULES, NAME_MAX, audienceText, blankRule, buildRules, draftFromGroup, draftProblems, matchText,
  ruleForField, ruleHint, ruleWithOp, rulesProblems, scheduledNote, valueKind,
} from './groupsShared';
import { actionErrorMessage } from './refusals';
import { useDiscardClose } from './useDiscardClose';

const PREVIEW_PAUSE_MS = 400;
const labelOnly = 'text-xs font-bold text-body';

// The value of one rule: a drop-down, a number or nothing, by what the test takes.
function ValueControl({ rule, index, tags, currencies, disabled, onChange }) {
  const kind = valueKind(rule);
  const def = FIELD_DEFS[rule.field];
  const label = `Value of rule ${index + 1}`;
  if (kind === 'none') {
    return <div className="h-10 flex items-center text-[13px] text-muted">No value needed</div>;
  }
  if (kind === 'days' || kind === 'count') {
    return (
      <TextField aria-label={label} inputMode="numeric" autoComplete="off" suffix={kind === 'days' ? 'days' : 'entries'}
        value={rule.value ?? ''} disabled={disabled}
        onChange={(e) => onChange({ ...rule, value: e.target.value.replace(/[^\d]/g, '') })} />
    );
  }
  let options;
  if (kind === 'choice' || kind === 'feature') {
    options = def.options;
  } else if (kind === 'tag') {
    options = [{ value: '', label: 'Pick a tag…' }, ...tags.map((t) => ({ value: t.id, label: t.name }))];
    if (rule.value && !tags.some((t) => t.id === rule.value)) options.push({ value: rule.value, label: 'Deleted tag' });
  } else {
    options = [{ value: '', label: 'Pick a currency…' }, ...(currencies ?? []).map((c) => ({ value: c.code, label: `${String(c.code).toUpperCase()} · ${c.name}` }))];
    if (rule.value && !(currencies ?? []).some((c) => c.code === rule.value)) options.push({ value: rule.value, label: String(rule.value).toUpperCase() });
  }
  return (
    <SelectField aria-label={label} value={rule.value ?? ''} disabled={disabled} onChange={(e) => onChange({ ...rule, value: e.target.value })}>
      {options.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
    </SelectField>
  );
}

function RuleRow({ rule, index, tags, currencies, disabled, canRemove, onChange, onRemove }) {
  const def = FIELD_DEFS[rule.field];
  const hint = ruleHint(rule);
  return (
    <li className="flex flex-col gap-1.5">
      {index > 0 && <span className="text-xs font-bold uppercase tracking-[0.06em] text-muted">and</span>}
      <div className="flex flex-col gap-2 md:flex-row md:items-start">
        <SelectField aria-label={`Field of rule ${index + 1}`} value={rule.field} disabled={disabled} className="md:basis-[170px] md:flex-none"
          onChange={(e) => onChange(ruleForField(e.target.value))}>
          {FIELD_ORDER.map((f) => <option key={f} value={f}>{FIELD_DEFS[f].label}</option>)}
        </SelectField>
        <SelectField aria-label={`Test of rule ${index + 1}`} value={rule.op} disabled={disabled || def.ops.length === 1} className="md:basis-[180px] md:flex-none"
          onChange={(e) => onChange(ruleWithOp(rule, e.target.value))}>
          {def.ops.map((o) => <option key={o.op} value={o.op}>{o.label}</option>)}
        </SelectField>
        <div className="flex items-start gap-2 md:flex-1 min-w-0">
          <div className="flex-1 min-w-0">
            <ValueControl rule={rule} index={index} tags={tags} currencies={currencies} disabled={disabled} onChange={onChange} />
          </div>
          <IconButton label={`Remove rule ${index + 1}`} icon={Trash2} onClick={onRemove} disabled={disabled || !canRemove} className="mt-1" />
        </div>
      </div>
      {hint && <span className="text-xs text-muted">{hint}</span>}
    </li>
  );
}

/**
 * "New group" / "Edit group" (admins and up). Rules are Field / Test / Value rows, all of which must match. The live count
 * asks the server once the typing pauses ("23 people match"); "Preview people" shows the sample it sent. `group` is null for a
 * new one. `tags` come from the page; the currencies are read here. onSaved(group, wasNew) closes the pop-up.
 */
export default function GroupEditor({ token, group, tags, onClose, onSaved }) {
  const [initial] = useState(() => draftFromGroup(group));
  const [draft, setDraft] = useState(initial);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [tried, setTried] = useState(false);
  const [showSample, setShowSample] = useState(false);
  const [currencies, setCurrencies] = useState([]);
  const [preview, setPreview] = useState({ key: null, data: null, error: '' });
  const [audience, setAudience] = useState({ data: null, error: false });

  const dirty = JSON.stringify(draft) !== JSON.stringify(initial);
  const requestClose = useDiscardClose(dirty, onClose, 'The group has not been saved.');

  const ruleErrors = useMemo(() => rulesProblems(draft.rules), [draft.rules]);
  const problems = useMemo(() => draftProblems(draft), [draft]);
  const rulesKey = ruleErrors.length === 0 ? JSON.stringify(buildRules(draft.rules)) : '';
  const current = rulesKey && preview.key === rulesKey ? preview : null;

  useEffect(() => {
    let cancelled = false;
    getAdminCurrencies(token).then((r) => { if (!cancelled) setCurrencies(Array.isArray(r?.items) ? r.items : []); }).catch(() => {});
    return () => { cancelled = true; };
  }, [token]);

  // Who a broadcast to the saved group reaches: the saved rules, not the draft (a new group has none yet).
  const groupId = group?.id;
  useEffect(() => {
    if (!groupId) return undefined;
    const ctrl = new AbortController();
    getGroupCount(token, groupId, ctrl.signal)
      .then((data) => { if (!ctrl.signal.aborted) setAudience({ data, error: false }); })
      .catch(() => { if (!ctrl.signal.aborted) setAudience({ data: null, error: true }); });
    return () => ctrl.abort();
  }, [token, groupId]);

  // The count follows the rules after a short pause; an answer for older rules is dropped.
  useEffect(() => {
    if (!rulesKey) return undefined;
    const ctrl = new AbortController();
    const timer = setTimeout(() => {
      previewGroup(token, JSON.parse(rulesKey), ctrl.signal)
        .then((data) => { if (!ctrl.signal.aborted) setPreview({ key: rulesKey, data, error: '' }); })
        .catch((err) => {
          if (!ctrl.signal.aborted) setPreview({ key: rulesKey, data: null, error: actionErrorMessage(err, 'Could not count who matches') });
        });
    }, PREVIEW_PAUSE_MS);
    return () => { clearTimeout(timer); ctrl.abort(); };
  }, [token, rulesKey]);

  const setRule = (i, rule) => setDraft((d) => ({ ...d, rules: d.rules.map((r, j) => (j === i ? rule : r)) }));
  const removeRule = (i) => setDraft((d) => ({ ...d, rules: d.rules.filter((_, j) => j !== i) }));
  const addRule = () => setDraft((d) => ({ ...d, rules: [...d.rules, blankRule()] }));

  const save = async () => {
    setTried(true);
    if (problems.length > 0) return;
    setBusy(true);
    setError('');
    try {
      const body = { name: draft.name.trim(), rules: buildRules(draft.rules) };
      const saved = group ? await updateGroup(token, group.id, body) : await createGroup(token, body);
      onSaved(saved, !group);
    } catch (err) {
      setError(actionErrorMessage(err, 'Could not save the group'));
      setBusy(false);
    }
  };

  const note = scheduledNote(group?.scheduled_broadcasts);
  const sample = current?.data?.sample ?? [];

  return (
    <Modal
      title={group ? 'Edit group' : 'New group'}
      size="lg"
      closeOnBackdrop={false}
      onClose={busy ? () => {} : requestClose}
      footer={(
        <>
          <Button onClick={requestClose} disabled={busy}>Cancel</Button>
          <Button variant="primary" onClick={save} busy={busy}>Save group</Button>
        </>
      )}
    >
      <TextField label="Name" value={draft.name} maxLength={NAME_MAX} autoFocus disabled={busy} placeholder="Plus ending soon"
        onChange={(e) => setDraft((d) => ({ ...d, name: e.target.value }))} />

      <div className="flex flex-col gap-2.5">
        <span className={labelOnly}>Who is in it</span>
        <ul className="m-0 p-0 list-none flex flex-col gap-2.5">
          {draft.rules.map((rule, i) => (
            <RuleRow key={i} rule={rule} index={i} tags={tags} currencies={currencies} disabled={busy}
              canRemove={draft.rules.length > 1} onChange={(next) => setRule(i, next)} onRemove={() => removeRule(i)} />
          ))}
        </ul>
        <div>
          <Button size="sm" icon={Plus} onClick={addRule} disabled={busy || draft.rules.length >= MAX_RULES}>Add rule</Button>
          {draft.rules.length >= MAX_RULES && <span className="ml-2 text-xs text-muted">A group has at most {MAX_RULES} rules.</span>}
        </div>
        <p className="m-0 text-xs text-muted">Everyone in the group matches every rule. Held accounts are never in a group.</p>
      </div>

      <div aria-live="polite" className="flex flex-col gap-2 p-3.5 rounded-[14px] bg-page border border-line">
        {ruleErrors.length > 0 ? (
          <span className="text-[13px] text-muted">Finish the rules to see who matches.</span>
        ) : current?.error ? (
          <span role="alert" className="text-[13px] text-red break-words">{current.error}</span>
        ) : current?.data ? (
          <>
            <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
              <span className="text-[15px] font-extrabold text-ink">{matchText(current.data.count)}</span>
              {current.data.count > 0 && (
                <Button size="sm" onClick={() => setShowSample((s) => !s)} aria-expanded={showSample}>
                  {showSample ? 'Hide people' : 'Preview people'}
                </Button>
              )}
            </div>
            <span className="text-xs text-muted">Counts every matching account, suspended ones too, as the Users list does.</span>
            {showSample && sample.length > 0 && (
              <>
                <span className="text-xs text-muted">{current.data.count > sample.length ? `The ${sample.length} newest of them:` : 'Everyone who matches:'}</span>
                <ul className="m-0 p-0 list-none flex flex-col max-h-48 overflow-y-auto">
                  {sample.map((p) => (
                    <li key={p.id} className="flex flex-wrap items-baseline gap-x-2 py-1.5 border-b border-line-soft last:border-b-0 min-w-0">
                      <span className="font-bold text-ink break-words">{p.name || 'No name'}</span>
                      <span className="text-xs text-muted break-all">{p.email}</span>
                    </li>
                  ))}
                </ul>
              </>
            )}
          </>
        ) : (
          <span aria-busy="true" aria-label="Counting who matches"><Skeleton className="h-4 w-40" /></span>
        )}
      </div>

      {group && (
        <div className="flex flex-col gap-1 text-[13px]">
          <span className={labelOnly}>Broadcast audience <Badge tone="grey">saved rules</Badge></span>
          {audience.error ? (
            <span className="text-muted">Could not work out the audience.</span>
          ) : audience.data ? (
            <span className="text-body break-words">{audienceText(audience.data)}</span>
          ) : (
            <span aria-busy="true" aria-label="Counting the audience"><Skeleton className="h-4 w-56" /></span>
          )}
        </div>
      )}

      {note && <p className="m-0 text-[13px] text-muted">{note}</p>}

      {tried && problems.length > 0 && (
        <ul role="alert" className={cx('m-0 pl-5 text-xs text-red flex flex-col gap-0.5')}>
          {problems.map((p) => <li key={p}>{p}</li>)}
        </ul>
      )}
      {error && <div role="alert" className="text-xs text-red break-words">{error}</div>}
    </Modal>
  );
}

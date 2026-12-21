import { useState, useEffect, useCallback, useMemo, useRef } from 'react';
import { AlertCircle, AlertTriangle, Check, ChevronDown, Lock } from 'lucide-react';
import {
  errorMessage, formatErrorDetail, canWrite, ApiError, getPlans, updatePlans, undoPlanChange, getPlanSchedules,
} from './api';
import {
  PLANS, FEATURES, PLAN_TONE, planLabel, featureLabel, FAMILY_MEMBERS_LABEL, FAMILY_PLACEHOLDERS_LABEL,
} from './planLabels';
import { useConfirm, useNotify } from './ui';
import {
  Badge, Card, DataTable, ErrorState, PageHeader, ReloadButton, Skeleton, TextArea, TextField, UnsavedBar,
} from './kit';
import { planChanges, changesSummary, planPriceLine, MODE_LABELS, OWNER_KEYS } from './plansDiff';
import { PlanLimitPicker } from './PlanLimitPicker';
import SettingsChanges, { StaleNotice } from './SettingsChanges';
import {
  withBase, baseOf, undoUntil, undoErrorText, changedSinceSave, touchesPrice,
} from './changesShared';
import PlanSchedules from './PlanSchedules';
import ScheduleChangeDialog from './ScheduleChangeDialog';
import { handEditWarning } from './schedulesShared';

const MAX_CONTACT_LENGTH = 500;
const MAX_PRICE_MMK = 1000000000;
const MAX_FAMILY_LIMIT = 50;
// Free has no price; only the paid plans get price fields.
const PAID_PLANS = PLANS.filter((p) => p !== 'free');

// ─── Draft helpers ────────────────────────────────────────────────────────────
// Quota, cost cap and prices are kept as text while typing and checked/converted when saving. An empty price is "not set".
const toDraft = (data) => ({
  plans: Object.fromEntries(PLANS.map((plan) => {
    const p = data.plans[plan];
    return [plan, {
      limits: Object.fromEntries(Object.entries(p.limits).map(([feature, lim]) => [feature, {
        mode: lim.mode,
        quota: lim.quota == null ? '' : String(lim.quota),
        period: lim.period ?? 'month',
      }])),
      cost: String(p.cost_cap_usd),
      monthly: p.price_monthly_mmk == null ? '' : String(p.price_monthly_mmk),
      yearly: p.price_yearly_mmk == null ? '' : String(p.price_yearly_mmk),
      famMembers: p.family_max_members == null ? '' : String(p.family_max_members),
      famPlaceholders: p.family_max_placeholders == null ? '' : String(p.family_max_placeholders),
    }];
  })),
  contact: { en: data.upgrade_contact?.en ?? '', my: data.upgrade_contact?.my ?? '' },
  owner: Object.fromEntries(OWNER_KEYS.map((key) => [key, data.owner_contact?.[key] ?? ''])),
});

const toBody = (draft) => ({
  plans: Object.fromEntries(PLANS.map((plan) => {
    const p = draft.plans[plan];
    return [plan, {
      limits: Object.fromEntries(Object.entries(p.limits).map(([feature, lim]) => [feature,
        lim.mode === 'counted'
          ? { mode: 'counted', quota: Number(lim.quota), period: lim.period }
          : { mode: lim.mode, quota: null, period: null }])),
      cost_cap_usd: Number(p.cost),
      price_monthly_mmk: plan !== 'free' && p.monthly !== '' ? Number(p.monthly) : null,
      price_yearly_mmk: plan !== 'free' && p.yearly !== '' ? Number(p.yearly) : null,
      family_max_members: Number(p.famMembers),
      family_max_placeholders: Number(p.famPlaceholders),
    }];
  })),
  upgrade_contact: { en: draft.contact.en, my: draft.contact.my },
  owner_contact: Object.fromEntries(OWNER_KEYS.map((key) => [key, draft.owner[key].trim()])),
});

// The same rules as the server (plans/contact.py), so a typo is caught before saving. The server's 422 stays the source of truth.
const validEmail = (text) => !text.trim() || /^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(text.trim());
const validViber = (text) => {
  const digits = text.replace(/[\s\-.()]/g, '');
  if (!digits) return true;
  return /^\+[0-9]{8,15}$/.test(digits.startsWith('09') ? `+95${digits.slice(1)}` : digits);
};

// Telegram: a number (only digits after the separators, with an optional leading +; the Viber rule; or a t.me/+… link)
// or a username: @name, name, or a t.me / telegram.me link, the name 5-32 of a-z A-Z 0-9 _ starting with a letter. A
// link may have http(s):// and one trailing slash.
const TELEGRAM_NAME = /^@?[a-z][a-z0-9_]{4,31}$/i;
const TELEGRAM_LINK = /^(?:https?:\/\/)?(?:t|telegram)\.me\/(.*?)\/?$/i;
const validTelegram = (text) => {
  const t = text.trim();
  if (!t.replace(/[\s\-.()]/g, '')) return true;
  const link = TELEGRAM_LINK.exec(t);
  const target = link ? link[1] : t;
  if (/^\+?[0-9]+$/.test(target.replace(/[\s\-.()]/g, '')) && (!link || target.startsWith('+'))) return validViber(target);
  if (link && target.startsWith('@')) return false;
  return TELEGRAM_NAME.test(target);
};

// Facebook page / Messenger links: http(s) or no scheme, one of the hosts, a page path; no user name, port or
// spaces; at most 300 characters (as typed and as stored with https://).
const MAX_LINK_LENGTH = 300;
const FACEBOOK_HOSTS = ['facebook.com', 'www.facebook.com', 'm.facebook.com', 'web.facebook.com', 'fb.com', 'www.fb.com', 'fb.me'];
const MESSENGER_HOSTS = ['m.me', 'messenger.com', 'www.messenger.com'];
const validLink = (text, hosts) => {
  const t = text.trim();
  if (!t) return true;
  if (t.length > MAX_LINK_LENGTH || /\s/.test(t)) return false;
  let rest = t;
  const scheme = /^([A-Za-z][A-Za-z0-9+.-]*):\/\//.exec(t);
  if (scheme) {
    if (!['http', 'https'].includes(scheme[1].toLowerCase())) return false;
    rest = t.slice(scheme[0].length);
  }
  const cut = rest.search(/[/?#]/);
  const host = (cut < 0 ? rest : rest.slice(0, cut)).toLowerCase();
  const tail = cut < 0 ? '' : rest.slice(cut);
  // A user name (user@host) or a port (host:443) makes it differ from every allowed host.
  if (!hosts.includes(host)) return false;
  const path = tail.split(/[?#]/)[0];
  if (path === '' || path === '/') return false;
  return `https://${host}${tail}`.length <= MAX_LINK_LENGTH;
};

const validCost = (text) => /^\d+(\.\d+)?$/.test(text.trim()) && Number(text) <= 999999;

// Empty (not set), or a whole number of kyat from 1 to 1,000,000,000.
const validPrice = (text) => text === '' || (/^\d+$/.test(text) && Number(text) >= 1 && Number(text) <= MAX_PRICE_MMK);

/** What the app shows next to the yearly price: 12 monthly payments vs one yearly one, rounded; null without both. */
const savePercent = (monthly, yearly) => {
  if (!validPrice(monthly) || !validPrice(yearly) || monthly === '' || yearly === '') return null;
  return Math.round((1 - Number(yearly) / (12 * Number(monthly))) * 100);
};

// A whole number from 0 to 50 (the family limits; empty is not allowed).
const validFamilyLimit = (text) => /^\d+$/.test(text) && Number(text) <= MAX_FAMILY_LIMIT;

const formatKs = (n) => `${Number(n).toLocaleString('en-US')} Ks`;

/** Problems the form can see before asking the server (the server's 422 stays the source of truth). */
const findProblems = (draft, features) => {
  const out = [];
  for (const plan of PLANS) {
    const p = draft.plans[plan];
    for (const feature of features) {
      const lim = p.limits[feature];
      if (lim.mode === 'counted' && !/^\d+$/.test(lim.quota)) {
        out.push(`${planLabel(plan)} · ${featureLabel(feature)}: enter a quota (a whole number, 0 or more)`);
      }
    }
    if (p.limits.chat?.mode === 'locked' && p.limits.chat_advanced && p.limits.chat_advanced.mode !== 'locked') {
      out.push(`${planLabel(plan)} · ${featureLabel('chat_advanced')}: can only be available when Chat is not locked`);
    }
    if (!validCost(p.cost)) out.push(`${planLabel(plan)}: the cost cap must be an amount in USD from 0 to 999999`);
    for (const [label, text] of [['members', p.famMembers], ['placeholders', p.famPlaceholders]]) {
      if (!validFamilyLimit(text)) out.push(`${planLabel(plan)}: the family ${label} limit must be a whole number from 0 to ${MAX_FAMILY_LIMIT}`);
    }
    if (plan !== 'free') {
      for (const [label, text] of [['monthly', p.monthly], ['yearly', p.yearly]]) {
        if (!validPrice(text)) out.push(`${planLabel(plan)}: the ${label} price must be a whole number of kyat from 1 to 1,000,000,000`);
      }
      if (p.yearly !== '' && p.monthly === '') out.push(`${planLabel(plan)}: a yearly price needs a monthly price`);
    }
  }
  if (!validEmail(draft.owner.email)) out.push('Your email: enter a valid email address');
  if (!validViber(draft.owner.viber)) {
    out.push('Your Viber number: enter it with the country code, like +959123456789 (or 09 123 456 789)');
  }
  if (!validTelegram(draft.owner.telegram)) {
    out.push('Telegram: enter a phone number with the country code (like +959123456789) or a username (like @yourname)');
  }
  if (!validLink(draft.owner.facebook, FACEBOOK_HOSTS)) {
    out.push('Facebook page link: enter a facebook.com, fb.com or fb.me link to your page, like facebook.com/yourpage');
  }
  if (!validLink(draft.owner.messenger, MESSENGER_HOSTS)) {
    out.push('Messenger link: enter an m.me or messenger.com link to your page, like m.me/yourpage');
  }
  return out;
};

/** 422 detail: one string (value errors joined by "; ") or FastAPI's list of error dicts. One readable line each. */
const errorLines = (err) => {
  if (err instanceof ApiError && err.status === 422) {
    const d = err.detail;
    if (Array.isArray(d)) {
      const lines = d.map((x) => formatErrorDetail([x], '')).filter(Boolean);
      if (lines.length) return lines;
    }
    if (typeof d === 'string') return d.split('; ').map((s) => s.trim()).filter(Boolean);
    return [formatErrorDetail(d, err.message)];
  }
  return [errorMessage(err, 'Request failed')];
};

// ─── Cells ────────────────────────────────────────────────────────────────────
const MODE_ICON = { locked: Lock, included: Check };

/** One limit as a compact button ("30 a month", "Locked", "Included"); pressing it opens the picker. */
const LimitCell = ({ plan, feature, lim, chatLocked, canEdit, onChange }) => {
  const [open, setOpen] = useState(false);
  const anchorRef = useRef(null);
  const label = `${planLabel(plan)} ${featureLabel(feature)}`;
  // The server never translates insights for Free, so this cell is always Locked.
  const alwaysLocked = plan === 'free' && feature === 'insight_translation';
  const advancedBlocked = feature === 'chat_advanced' && chatLocked;
  const mode = alwaysLocked ? 'locked' : lim.mode;
  const Icon = MODE_ICON[mode];
  const text = mode === 'counted' ? `${lim.quota === '' ? '\u2014' : lim.quota} ${lim.period === 'week' ? 'a week' : 'a month'}` : MODE_LABELS[mode];
  const face = (
    <>
      {mode === 'counted'
        ? <span><b className="text-ink">{lim.quota === '' ? '\u2014' : lim.quota}</b> {lim.period === 'week' ? 'a week' : 'a month'}</span>
        : (
          <>
            <Icon size={14} aria-hidden="true" className="flex-shrink-0" />
            <span>{MODE_LABELS[mode]}</span>
          </>
        )}
      {advancedBlocked && lim.mode !== 'locked' && <AlertTriangle size={13} aria-hidden="true" className="flex-shrink-0 text-gold" />}
    </>
  );
  if (!canEdit || alwaysLocked) {
    return (
      <span
        title={alwaysLocked ? 'Always locked: Free never gets translated insights.' : undefined}
        className="inline-flex items-center gap-1.5 text-sm font-semibold text-body"
      >
        {face}
      </span>
    );
  }
  return (
    <>
      <button
        ref={anchorRef}
        type="button"
        aria-haspopup="dialog"
        aria-expanded={open}
        aria-label={`${label} limit: ${text}. Change it`}
        onClick={() => setOpen((o) => !o)}
        className="inline-flex items-center gap-1.5 h-9 pl-3 pr-2 rounded-xl border border-outline bg-card text-sm font-semibold text-body cursor-pointer hover:bg-hover focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-jade"
      >
        {face}
        <ChevronDown size={14} aria-hidden="true" className="flex-shrink-0 text-muted" />
      </button>
      {open && (
        <PlanLimitPicker
          anchorRef={anchorRef}
          title={`${planLabel(plan)} \u00b7 ${featureLabel(feature)}`}
          plan={plan}
          lim={lim}
          blockedModes={advancedBlocked ? ['included', 'counted'] : []}
          note={advancedBlocked ? 'Needs Chat to be available.' : undefined}
          onCancel={() => { setOpen(false); anchorRef.current?.focus(); }}
          onDone={(next) => { setOpen(false); onChange(next); anchorRef.current?.focus(); }}
        />
      )}
    </>
  );
};

const PriceCard = ({ plan, monthly, yearly, disabled, onChange }) => {
  const save = savePercent(monthly, yearly);
  return (
    <Card title={`${planLabel(plan)} prices`} actions={<Badge tone={PLAN_TONE[plan]}>{planLabel(plan)}</Badge>}>
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
        <TextField id={`price-${plan}-monthly`} label="Monthly" aria-label={`${planLabel(plan)} monthly price in kyat`} suffix="Ks"
          inputMode="numeric" maxLength={10} placeholder="Not set" disabled={disabled} value={monthly}
          onChange={(e) => onChange('monthly', e.target.value.replace(/\D/g, ''))} />
        <TextField id={`price-${plan}-yearly`} label="Yearly (optional)" aria-label={`${planLabel(plan)} yearly price in kyat`} suffix="Ks"
          inputMode="numeric" maxLength={10} placeholder="Not set" disabled={disabled} value={yearly}
          onChange={(e) => onChange('yearly', e.target.value.replace(/\D/g, ''))} />
      </div>
      {save !== null && save > 0 && (
        <p className="m-0 text-xs text-jade">{formatKs(yearly)} a year · save {save}%</p>
      )}
      {save !== null && save <= 0 && (
        <p className="m-0 text-xs text-gold flex items-start gap-1.5">
          <AlertTriangle size={13} aria-hidden="true" className="flex-shrink-0 mt-px" />
          <span>No saving: 12 months at the monthly price cost {formatKs(Number(monthly) * 12)}.</span>
        </p>
      )}
      <p className="m-0 text-xs text-muted">The app shows a price only once it is set. With a yearly price, it shows how much that saves.</p>
    </Card>
  );
};

// ─── Page ─────────────────────────────────────────────────────────────────────
const PlansSettings = ({ token, adminRole }) => {
  const writable = canWrite(adminRole);
  const [saved, setSaved] = useState(null);       // last data from the server
  const [draft, setDraft] = useState(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState(null);   // { errors, stale }
  const [base, setBase] = useState(null);         // head_change_id of the answer the values on screen came from
  const [changesKey, setChangesKey] = useState(0); // bumped to reload the Changes card
  const [schedules, setSchedules] = useState(null);   // null until loaded
  const [schedulesError, setSchedulesError] = useState(null);
  const [scheduling, setScheduling] = useState(false); // the Schedule dialog is open
  const askConfirm = useConfirm();
  const notify = useNotify();

  // Counts every read and save of the values: an answer is used only if nothing newer started (or finished) after it was
  // asked for, so an old read can't put old values, base or draft back over a newer one.
  const plansSeq = useRef(0);

  const fetchPlans = useCallback(async () => {
    plansSeq.current += 1;
    const mine = plansSeq.current;
    try {
      const data = await getPlans(token);
      if (mine !== plansSeq.current) return;
      setSaved(data);
      setBase(baseOf(data));
      setDraft(toDraft(data));
      setLoadError(null);
    } catch (err) {
      if (mine !== plansSeq.current) return;
      setLoadError(errorMessage(err, 'Failed to load the plans'));
    } finally {
      if (mine === plansSeq.current) setLoading(false);
    }
  }, [token]);

  const fetchSchedules = useCallback(async () => {
    try {
      const data = await getPlanSchedules(token);
      setSchedules(data.items);
      setSchedulesError(null);
    } catch (err) {
      setSchedulesError(errorMessage(err, 'Could not load the scheduled changes.'));
    }
  }, [token]);

  useEffect(() => {
    fetchPlans();
    fetchSchedules();
  }, [fetchPlans, fetchSchedules]);

  const reload = () => {
    setLoading(true);
    setMessage(null);
    setScheduling(false);
    fetchPlans();
    fetchSchedules();
    setChangesKey((k) => k + 1);
  };

  // Features in the catalogue's order; any the server adds later still show up, so a save never drops one.
  const features = useMemo(() => {
    const keys = Object.keys(saved?.plans?.free?.limits ?? {});
    const rank = (f) => (FEATURES.includes(f) ? FEATURES.indexOf(f) : FEATURES.length);
    return keys.sort((a, b) => rank(a) - rank(b));
  }, [saved]);

  const problems = useMemo(() => (draft ? findProblems(draft, features) : []), [draft, features]);
  // What the bar and the confirm list; Save needs at least one visible change (a stale quota under Locked/Included is not one).
  const changes = useMemo(
    () => (saved && draft ? planChanges(toDraft(saved), draft, features) : []),
    [saved, draft, features],
  );

  const dirtyRef = useRef(false);   // for the Undo on a toast, which outlives the render that made it
  dirtyRef.current = changes.length > 0;

  const setLimit = (plan, feature, lim) => setDraft((d) => ({
    ...d,
    plans: { ...d.plans, [plan]: { ...d.plans[plan], limits: { ...d.plans[plan].limits, [feature]: lim } } },
  }));
  const setCost = (plan, cost) => setDraft((d) => ({ ...d, plans: { ...d.plans, [plan]: { ...d.plans[plan], cost } } }));
  const setPrice = (plan, key, text) => setDraft((d) => ({ ...d, plans: { ...d.plans, [plan]: { ...d.plans[plan], [key]: text } } }));
  const setContact = (lang, text) => setDraft((d) => ({ ...d, contact: { ...d.contact, [lang]: text } }));
  const setOwner = (key, text) => setDraft((d) => ({ ...d, owner: { ...d.owner, [key]: text } }));

  const discard = () => {
    setDraft(toDraft(saved));
    setMessage(null);
  };

  // A schedule was created: the edited values were not saved, so the draft goes; the values, their base, the schedules
  // and the change list are read again.
  const scheduled = (schedule) => {
    setScheduling(false);
    setMessage(null);
    setDraft(toDraft(saved));
    notify('success', `Scheduled \u201c${schedule?.name ?? ''}\u201d.`);
    fetchPlans();
    fetchSchedules();
    setChangesKey((k) => k + 1);
  };

  // After Cancel or End now (worked or refused). A running End now changes the values, so it is only offered with no
  // edits on the page; with edits the values and their base are left alone (a save would be refused as out of date).
  const scheduleChanged = () => {
    fetchSchedules();
    setChangesKey((k) => k + 1);
    if (!dirtyRef.current) fetchPlans();
  };

  // The Undo on the "Saved Plans" toast: puts the change back, then shows what is true now (values, base and list).
  const undoSave = async (changeId) => {
    // Never replace a draft the person has started typing since the save.
    if (dirtyRef.current) {
      notify('info', 'Save or discard your edits first, then undo from the Changes card.');
      return;
    }
    try {
      await undoPlanChange(token, changeId);
      setMessage(null);   // the values are fresh, so a "someone saved" notice no longer applies
      notify('success', 'Undone.');
    } catch (err) {
      notify('error', undoErrorText(err));
    }
    fetchPlans();
    setChangesKey((k) => k + 1);
  };

  // Saves the draft. Never throws: a refusal is shown on the page and the draft stays as it is (nothing is merged or
  // retried). The base is always sent (null too): it is the head of the answer these values came from.
  const save = async () => {
    const savedPrice = touchesPrice(changes);   // by the diff's keys, as they were when this save began
    setBusy(true);
    setMessage(null);
    plansSeq.current += 1;   // a read asked for before this save must not land over it
    try {
      const res = await updatePlans(token, withBase(toBody(draft), base));
      plansSeq.current += 1;   // ...nor one asked for while it ran
      setLoading(false);
      setSaved(res);
      setDraft(toDraft(res));
      setBase(baseOf(res));   // read under the lock, so it matches the values just saved
      setChangesKey((k) => k + 1);
      if (!res.change_id) notify('info', 'Nothing was changed.');
      // Undoing a price needs a super admin (the server refuses anyone else), so no Undo is offered for one.
      else if (savedPrice && adminRole !== 'super_admin') notify('success', 'Saved Plans');
      else notify('success', 'Saved Plans', { action: { label: 'Undo', onClick: () => undoSave(res.change_id) }, until: undoUntil() });
      return true;
    } catch (err) {
      const stale = changedSinceSave(err);
      if (stale) setMessage({ errors: [stale], stale: true });
      else {
        // The notice summarises; the inline list keeps the server's per-field detail.
        setMessage({ errors: errorLines(err) });
        notify('error', 'Failed to save plans');
      }
      return false;
    } finally {
      setBusy(false);
    }
  };

  // A price edit always goes through the review: money keeps a confirmation.
  // A running schedule's field edited by hand also goes through the review, which says it won't go back by itself.
  const handWarning = handEditWarning(changes, schedules);
  const saveNow = () => (touchesPrice(changes) || handWarning ? handleReview() : save());

  const handleReview = async () => {
    const count = `${changes.length} ${changes.length === 1 ? 'change' : 'changes'}`;
    await askConfirm({
      title: `Save ${count} to Plans?`,
      message: (
        <>
          <div>People get the new limits and prices within about a minute.</div>
          {handWarning && <div className="mt-2 text-gold font-semibold">{handWarning}</div>}
          <ul className="list-none m-0 mt-3 p-0 flex flex-col gap-1.5">
            {changes.map((c) => (
              <li key={`${c.group}|${c.label}`} className="break-words text-[13px]">
                <span className="text-muted">{c.group} · {c.label}: </span>{c.from} → <b className="text-ink">{c.to}</b>
              </li>
            ))}
          </ul>
        </>
      ),
      confirmLabel: 'Save now',
      cancelLabel: 'Back to editing',
      tone: 'warning',
      errorText: 'Failed to save plans',
      run: async () => { await save(); },
    });
  };

  if (loading && !draft) {
    return (
      <div aria-busy="true" aria-label="Loading plans" className="flex flex-col gap-4">
        <Skeleton className="h-8 w-40" />
        <Skeleton className="h-64 w-full" />
      </div>
    );
  }

  const canEdit = writable && !busy;

  return (
    <div className="animate-slideIn flex flex-col gap-6">
      <PageHeader
        group="App"
        title="Plans"
        description="Limits, prices and family sizes for Free, Plus and Pro. The app picks up a change within about a minute."
        actions={<ReloadButton onClick={reload} loading={loading} />}
      />

      {loadError && <ErrorState title={loadError} onRetry={reload} />}

      {draft && (
        <>
          {writable && changes.length > 0 && (
            <UnsavedBar
              summary={changesSummary(changes)}
              onDiscard={discard}
              onSave={saveNow}
              saveLabel="Save now"
              busy={busy}
              disabled={problems.length > 0}
            >
              <button
                type="button"
                onClick={handleReview}
                disabled={busy || problems.length > 0}
                className="h-9 px-3.5 rounded-full border border-toast-accent bg-transparent text-toast-accent text-sm font-bold cursor-pointer disabled:opacity-60 disabled:cursor-not-allowed focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-toast-accent"
              >
                Review
              </button>
              <button
                type="button"
                onClick={() => setScheduling(true)}
                disabled={busy || problems.length > 0}
                className="h-9 px-3.5 rounded-full border border-toast-accent bg-transparent text-toast-accent text-sm font-bold cursor-pointer disabled:opacity-60 disabled:cursor-not-allowed focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-toast-accent"
              >
                Schedule…
              </button>
            </UnsavedBar>
          )}

          {writable && problems.length > 0 && (
            <div className="p-3 bg-gold-container text-gold rounded-xl text-xs font-medium space-y-1">
              {problems.map((p, i) => (
                <div key={i} className="flex items-start gap-1.5 min-w-0">
                  <AlertTriangle size={14} aria-hidden="true" className="flex-shrink-0 mt-px" />
                  <span className="min-w-0 break-words">{p}</span>
                </div>
              ))}
            </div>
          )}

          {message?.stale && <StaleNotice text={message.errors[0]} onReload={reload} />}

          {message?.errors?.length > 0 && !message.stale && (
            <div role="alert" className="p-3 bg-red-container text-red-deep rounded-xl text-xs font-medium space-y-1">
              {message.errors.map((e, i) => (
                <div key={i} className="flex items-start gap-1.5 min-w-0">
                  <AlertCircle size={14} aria-hidden="true" className="flex-shrink-0 mt-px" />
                  <span className="min-w-0 break-words">{e}</span>
                </div>
              ))}
            </div>
          )}

          <fieldset disabled={!writable || busy} className="border-0 p-0 m-0 min-w-0 flex flex-col gap-6">
            <Card
              padded={false}
              title="Limits"
              subtitle={writable
                ? 'What each plan can use. Pick a cell to lock it, include it, or count it per week or month.'
                : 'What each plan can use: locked, included, or counted per week or month.'}
              actions={<Badge tone="blue">Free never gets translated insights</Badge>}
            >
              <div className="border-t border-line">
                <DataTable minWidth={640} aria-label="Plan limits">
                  <thead>
                    <tr>
                      <th scope="col">Feature</th>
                      {PLANS.map((plan) => (
                        <th key={plan} scope="col">
                          <div className="flex flex-col gap-0.5">
                            <span className="text-sm font-bold text-ink">{planLabel(plan)}</span>
                            <span className="text-xs font-semibold text-muted">{planPriceLine(plan, draft.plans[plan].monthly)}</span>
                          </div>
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {features.map((feature) => (
                      <tr key={feature}>
                        <td><span className="font-bold text-ink">{featureLabel(feature)}</span></td>
                        {PLANS.map((plan) => (
                          <td key={plan}>
                            <LimitCell
                              plan={plan}
                              feature={feature}
                              lim={draft.plans[plan].limits[feature]}
                              chatLocked={draft.plans[plan].limits.chat?.mode === 'locked'}
                              canEdit={canEdit}
                              onChange={(lim) => setLimit(plan, feature, lim)}
                            />
                          </td>
                        ))}
                      </tr>
                    ))}
                    <tr>
                      <td>
                        <div className="flex flex-col gap-0.5">
                          <span className="font-bold text-ink">Monthly AI cost cap</span>
                          <span className="text-xs text-muted">Per person, in USD. People never see it.</span>
                        </div>
                      </td>
                      {PLANS.map((plan) => (
                        <td key={plan}>
                          <TextField
                            aria-label={`${planLabel(plan)} monthly cost cap in USD`}
                            suffix="USD"
                            inputMode="decimal"
                            value={draft.plans[plan].cost}
                            onChange={(e) => setCost(plan, e.target.value.replace(/[^\d.]/g, ''))}
                            className="min-w-[120px]"
                          />
                        </td>
                      ))}
                    </tr>
                  </tbody>
                </DataTable>
              </div>
            </Card>

            <div className="grid grid-cols-1 lg:grid-cols-2 xl:grid-cols-3 gap-4 items-start">
              {PAID_PLANS.map((plan) => (
                <PriceCard
                  key={plan}
                  plan={plan}
                  monthly={draft.plans[plan].monthly}
                  yearly={draft.plans[plan].yearly}
                  disabled={!writable || busy}
                  onChange={(key, text) => setPrice(plan, key, text)}
                />
              ))}
              <Card padded={false} title="Family limits" subtitle="Most people per family book">
                <div className="border-t border-line">
                  <DataTable minWidth={300} aria-label="Family limits">
                    <thead>
                      <tr>
                        <th scope="col">Plan</th>
                        <th scope="col">Members</th>
                        <th scope="col">Placeholders</th>
                      </tr>
                    </thead>
                    <tbody>
                      {PLANS.map((plan) => {
                        const p = draft.plans[plan];
                        return (
                          <tr key={plan}>
                            <td><span className="font-bold text-ink">{planLabel(plan)}</span></td>
                            <td>
                              <TextField
                                id={`family-${plan}-members`}
                                aria-label={`${planLabel(plan)} ${FAMILY_MEMBERS_LABEL}`}
                                inputMode="numeric" maxLength={2} placeholder="0" className="!w-20"
                                error={p.famMembers !== '' && !validFamilyLimit(p.famMembers) ? `0 to ${MAX_FAMILY_LIMIT}` : undefined}
                                value={p.famMembers}
                                onChange={(e) => setPrice(plan, 'famMembers', e.target.value.replace(/\D/g, ''))}
                              />
                            </td>
                            <td>
                              <TextField
                                id={`family-${plan}-placeholders`}
                                aria-label={`${planLabel(plan)} ${FAMILY_PLACEHOLDERS_LABEL}`}
                                inputMode="numeric" maxLength={2} placeholder="0" className="!w-20"
                                error={p.famPlaceholders !== '' && !validFamilyLimit(p.famPlaceholders) ? `0 to ${MAX_FAMILY_LIMIT}` : undefined}
                                value={p.famPlaceholders}
                                onChange={(e) => setPrice(plan, 'famPlaceholders', e.target.value.replace(/\D/g, ''))}
                              />
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </DataTable>
                </div>
                <p className="m-0 px-5 pb-5 pt-1 text-xs leading-normal text-muted">
                  Members counts the owner. Each limit is from 0 to {MAX_FAMILY_LIMIT}. Lowering a limit never removes anyone; it only
                  stops new invites and placeholders. Only Plus and Pro owners can create a family, whatever Free is set to.
                </p>
              </Card>
            </div>

            <div className="grid grid-cols-1 lg:grid-cols-2 gap-4 items-start">
              <Card title="Upgrade contact" subtitle="Shown in the app when someone hits a limit and an upgrade would help.">
                <TextArea id="contact-en" label="English" lang="en" rows={3} maxLength={MAX_CONTACT_LENGTH}
                  value={draft.contact.en} onChange={(e) => setContact('en', e.target.value)}
                  hint={`${draft.contact.en.length}/${MAX_CONTACT_LENGTH} characters`} />
                <TextArea id="contact-my" label="Myanmar" lang="my" rows={3} maxLength={MAX_CONTACT_LENGTH}
                  value={draft.contact.my} onChange={(e) => setContact('my', e.target.value)}
                  hint={`${draft.contact.my.length}/${MAX_CONTACT_LENGTH} characters`} />
              </Card>
              <Card title="Your contact details" subtitle="Shown next to the upgrade message, and in the notice a person gets when you close their upgrade request. Leave one empty to hide it.">
                <TextField id="owner-email" label="Email" type="email" placeholder="you@example.com" maxLength={254}
                  value={draft.owner.email} onChange={(e) => setOwner('email', e.target.value)} />
                <TextField id="owner-viber" label="Viber" type="tel" placeholder="09 123 456 789" maxLength={30}
                  hint="With the country code, like +959123456789. A Myanmar number starting with 09 is converted to +959…"
                  value={draft.owner.viber} onChange={(e) => setOwner('viber', e.target.value)} />
                <TextField id="owner-telegram" label="Telegram" placeholder="09 123 456 789 or @yourname" maxLength={64}
                  hint="A number with the country code (09… becomes +959…, t.me/+959… works too), or a username like @yourname or t.me/yourname"
                  value={draft.owner.telegram} onChange={(e) => setOwner('telegram', e.target.value)} />
                <TextField id="owner-facebook" label="Facebook page link" type="url" placeholder="facebook.com/yourpage" maxLength={MAX_LINK_LENGTH}
                  hint="A facebook.com, fb.com or fb.me link to your page. It is saved as an https:// link."
                  value={draft.owner.facebook} onChange={(e) => setOwner('facebook', e.target.value)} />
                <TextField id="owner-messenger" label="Messenger link" type="url" placeholder="m.me/yourpage" maxLength={MAX_LINK_LENGTH}
                  hint="An m.me or messenger.com link to your page. It is saved as an https:// link."
                  value={draft.owner.messenger} onChange={(e) => setOwner('messenger', e.target.value)} />
              </Card>
            </div>
          </fieldset>

          <SettingsChanges
            token={token}
            area="plans"
            writable={writable}
            reloadKey={changesKey}
            locked={changes.length > 0}
            onUndone={() => { setMessage(null); fetchPlans(); }}
          >
            <PlanSchedules
              token={token}
              role={adminRole}
              schedules={schedules}
              error={schedulesError}
              locked={changes.length > 0}
              onRetry={fetchSchedules}
              onChanged={scheduleChanged}
            />
          </SettingsChanges>

          {scheduling && (
            <ScheduleChangeDialog
              token={token}
              role={adminRole}
              changes={changes}
              body={withBase(toBody(draft), base)}
              onClose={() => setScheduling(false)}
              onScheduled={scheduled}
              onReload={reload}
            />
          )}
        </>
      )}
    </div>
  );
};

export default PlansSettings;

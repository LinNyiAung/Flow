import { useState, useEffect, useCallback } from 'react';
import { Plus, Edit2, Trash2, Save } from 'lucide-react';
import { apiRequest, errorMessage } from './api';
import { ConfirmDialog } from './ui';
import { useDiscardClose } from './useDiscardClose';
import { Badge, Button, Card, ErrorState, IconButton, Modal, Segmented, cx, labelClass, inputClass, textAreaClass } from './kit';
import { PLANS, planLabel } from './planLabels';
import { statusOf, announcementMeta, announcementCounts, announcementWhen } from './announcementsShared';
import {
  isoToLocalInput, localInputToIso, errorLines,
} from './appControlShared';
import { ErrorBox, NoticeBox, Counter } from './AppControlParts';

const MAX_TEXT = 500;
const MAX_LINK = 500;
const MAX_LABEL = 40;
const BASE = '/api/admin/app-control/announcements';

const emptyForm = () => ({
  id: null, textEn: '', textMy: '', style: 'info', linkUrl: '', labelEn: '', labelMy: '',
  plans: [...PLANS], startsAt: isoToLocalInput(new Date().toISOString()), endsAt: '',
});

const toForm = (a) => ({
  id: a.id, textEn: a.text_en, textMy: a.text_my, style: a.style, linkUrl: a.link_url ?? '',
  labelEn: a.link_label_en ?? '', labelMy: a.link_label_my ?? '', plans: [...a.plans],
  startsAt: isoToLocalInput(a.starts_at), endsAt: isoToLocalInput(a.ends_at),
});

const toBody = (f) => ({
  text_en: f.textEn.trim(), text_my: f.textMy.trim(), style: f.style,
  link_url: f.linkUrl.trim() || null, link_label_en: f.labelEn.trim() || null, link_label_my: f.labelMy.trim() || null,
  plans: f.plans, starts_at: localInputToIso(f.startsAt), ends_at: localInputToIso(f.endsAt),
});

const ORDER = ['live', 'scheduled', 'ended'];
const STATE = {
  live: { label: 'Live now', tone: 'jade', dot: 'bg-jade' },
  scheduled: { label: 'Scheduled', tone: 'blue', dot: 'bg-blue' },
  ended: { label: 'Ended', tone: 'grey', dot: 'bg-muted' },
};

const STYLE_BOX = {
  info: 'bg-blue-container text-blue',
  warning: 'bg-gold-container text-gold',
};

/** One announcement as the app shows it in one language. `caption` names the language (the form's preview uses it). */
const BannerPreview = ({ lang, style, text, linkUrl, label, caption = false }) => (
  <div className={`px-3 py-2.5 rounded-xl text-[13px] font-semibold ${lang === 'my' ? 'leading-[1.6]' : 'leading-[1.45]'} ${STYLE_BOX[style] ?? STYLE_BOX.info}`}>
    {caption && <div className="text-[10px] font-bold uppercase tracking-wider opacity-70 mb-1">{lang === 'en' ? 'English' : 'Myanmar'}</div>}
    <div lang={lang} className="break-words whitespace-pre-wrap">{text || '\u2026'}</div>
    {linkUrl && <div className="mt-1 text-xs font-bold underline">{label || 'Open'}</div>}
  </div>
);

const Row = ({ a, status, writable, onEdit, onDelete }) => {
  const state = STATE[status];
  return (
    <div className="flex flex-col gap-2.5 py-3.5 border-b border-line-soft last:border-b-0">
      <div className="flex flex-wrap items-center gap-2 min-w-0">
        <Badge tone={state.tone}><span aria-hidden="true" className={`w-1.5 h-1.5 rounded-full ${state.dot}`} />{state.label}</Badge>
        <p className="m-0 text-[13px] font-medium leading-normal text-muted break-words">{announcementMeta(a, status)}</p>
        <span className="flex-1" />
        {writable && (
          <>
            <Button variant="ghost" size="sm" icon={Edit2} onClick={() => onEdit(a)} aria-label="Edit announcement">Edit</Button>
            <IconButton size="sm" icon={Trash2} label="Delete announcement" onClick={() => onDelete(a)} className="!text-red" />
          </>
        )}
      </div>
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
        <BannerPreview lang="en" style={a.style} text={a.text_en} linkUrl={a.link_url} label={a.link_label_en} />
        <BannerPreview lang="my" style={a.style} text={a.text_my} linkUrl={a.link_url} label={a.link_label_my} />
      </div>
    </div>
  );
};
const Announcements = ({ token, writable, reloadKey = 0, onChanged }) => {
  const [items, setItems] = useState(null);
  const [loadError, setLoadError] = useState(null);
  const [form, setForm] = useState(null);          // the create/edit form, or null
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState(null);    // { errors, notice } for the page
  const [formErrors, setFormErrors] = useState(null);
  const [deleting, setDeleting] = useState(null);
  const [baseline, setBaseline] = useState('');     // the form as it was when it opened, to tell whether anything was typed
  const openForm = (next) => { setForm(next); setBaseline(JSON.stringify(next)); setFormErrors(null); setMessage(null); };
  const requestClose = useDiscardClose(!!form && JSON.stringify(form) !== baseline, () => setForm(null), 'You have typed an announcement that is not saved yet.');

  const load = useCallback(async () => {
    try {
      setItems(await apiRequest(BASE, { token }));
      setLoadError(null);
    } catch (err) {
      setLoadError(errorMessage(err, 'Failed to load announcements'));
    }
  }, [token]);

  useEffect(() => {
    load();
  }, [load, reloadKey]);   // reloadKey: the page asks for a fresh list (an undo of an announcement change)

  const set = (patch) => setForm((f) => ({ ...f, ...patch }));
  const togglePlan = (plan) => setForm((f) => ({
    ...f, plans: f.plans.includes(plan) ? f.plans.filter((p) => p !== plan) : [...f.plans, plan],
  }));

  const submit = async () => {
    setBusy(true);
    setFormErrors(null);
    setMessage(null);
    try {
      const body = toBody(form);
      if (form.id) await apiRequest(`${BASE}/${encodeURIComponent(form.id)}`, { token, method: 'PUT', body });
      else await apiRequest(BASE, { token, method: 'POST', body });
      setMessage({ notice: form.id ? 'Announcement updated.' : 'Announcement created.' });
      setForm(null);
      if (onChanged) onChanged();
      await load();
    } catch (err) {
      setFormErrors(errorLines(err));
    } finally {
      setBusy(false);
    }
  };

  const confirmDelete = async () => {
    setBusy(true);
    setMessage(null);
    try {
      await apiRequest(`${BASE}/${encodeURIComponent(deleting.id)}`, { token, method: 'DELETE' });
      setMessage({ notice: 'Announcement deleted.' });
      setDeleting(null);
      if (onChanged) onChanged();
      await load();
    } catch (err) {
      setDeleting(null);
      setMessage({ errors: errorLines(err) });
    } finally {
      setBusy(false);
    }
  };

  const now = new Date();
  const formValid = form && form.textEn.trim() && form.textMy.trim() && form.plans.length > 0 && form.startsAt
    && form.textEn.length <= MAX_TEXT && form.textMy.length <= MAX_TEXT;

  const lbl = cx(labelClass, 'block mb-1.5');

  if (!writable) {
    const all = items ?? [];
    const open = all.filter((a) => statusOf(a, now) !== 'ended');
    const ended = all.filter((a) => statusOf(a, now) === 'ended');
    const list = (rows) => (
      <ul className="list-none m-0 p-0">
        {rows.map((a) => (
          <li key={a.id} className="flex flex-col gap-1.5 py-3 border-b border-line-soft last:border-b-0 text-sm">
            <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1">
              <span className="text-body">{announcementWhen(a, statusOf(a, now), now)}</span>
              <span className="text-xs text-muted">{announcementMeta(a, statusOf(a, now), now).split(' \u00b7 ').slice(0, 2).join(' \u00b7 ')}</span>
            </div>
            <BannerPreview lang="en" style={a.style} text={a.text_en} linkUrl={a.link_url} label={a.link_label_en} />
            <BannerPreview lang="my" style={a.style} text={a.text_my} linkUrl={a.link_url} label={a.link_label_my} />
          </li>
        ))}
      </ul>
    );
    return (
      <Card title="Announcements" subtitle={items ? announcementCounts(items, now) : undefined}>
        {loadError && <ErrorState title="Couldn't load this" text={loadError} onRetry={load} />}
        {open.length > 0 && <div className="-mt-2.5">{list(open)}</div>}
        {ended.length > 0 && (
          <details className="border-t border-line-soft pt-3">
            <summary className="cursor-pointer text-[13px] font-bold text-jade">Ended ({ended.length})</summary>
            {list(ended)}
          </details>
        )}
      </Card>
    );
  }

  return (
    <div className="flex flex-col gap-4">
      <Card
        title="Announcements"
        subtitle="A banner at the top of the app's home screen."
        actions={writable && !form && (
          <Button variant="primary" size="sm" icon={Plus} onClick={() => openForm(emptyForm())}>
            New announcement
          </Button>
        )}
      >
        <ErrorBox lines={message?.errors} />
        <NoticeBox text={message?.notice} />

        {loadError && <ErrorState title="Couldn't load this" text={loadError} onRetry={load} />}

        {items && items.length === 0 && <p className="m-0 text-sm text-muted">No announcements yet.</p>}
        {items && items.length > 0 && (
          <div className="-mt-2.5">
            {ORDER.flatMap((status) => items.filter((a) => statusOf(a, now) === status).map((a) => (
              <Row key={a.id} a={a} status={status} writable={writable} onEdit={(x) => openForm(toForm(x))} onDelete={setDeleting} />
            )))}
          </div>
        )}
        <p className="m-0 text-[13px] leading-normal text-muted">
          If several are live, the newest one shows. Changes show in the app the next time it starts or comes back to the front.
        </p>
      </Card>

      {form && (
        <Modal
          title={form.id ? 'Edit announcement' : 'New announcement'}
          size="lg"
          onClose={busy ? () => {} : requestClose}
          footer={(
            <>
              <Button onClick={requestClose} disabled={busy}>Cancel</Button>
              <Button variant="primary" icon={Save} onClick={submit} busy={busy} disabled={!formValid}>
                {form.id ? 'Save announcement' : 'Create announcement'}
              </Button>
            </>
          )}
        >
          <fieldset disabled={busy} className="border-0 p-0 m-0 min-w-0 flex flex-col gap-4">
            <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
              <div className="min-w-0">
                <label htmlFor="ann-text-en" className={lbl}>English text</label>
                <textarea id="ann-text-en" lang="en" rows={3} value={form.textEn} onChange={(e) => set({ textEn: e.target.value })} className={textAreaClass} />
                <Counter value={form.textEn} max={MAX_TEXT} />
              </div>
              <div className="min-w-0">
                <label htmlFor="ann-text-my" className={lbl}>Myanmar text</label>
                <textarea id="ann-text-my" lang="my" rows={3} value={form.textMy} onChange={(e) => set({ textMy: e.target.value })} className={textAreaClass} />
                <Counter value={form.textMy} max={MAX_TEXT} />
              </div>
            </div>
            <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
              <div className="min-w-0">
                <span className={lbl}>Style</span>
                <Segmented label="Style" value={form.style} onChange={(style) => set({ style })}
                  options={[{ value: 'info', label: 'Info' }, { value: 'warning', label: 'Warning' }]} />
              </div>
              <div className="min-w-0">
                <label htmlFor="ann-start" className={lbl}>Starts (your local time)</label>
                <input id="ann-start" type="datetime-local" value={form.startsAt} onChange={(e) => set({ startsAt: e.target.value })} className={inputClass} />
              </div>
              <div className="min-w-0">
                <label htmlFor="ann-end" className={lbl}>Ends (optional)</label>
                <input id="ann-end" type="datetime-local" value={form.endsAt} onChange={(e) => set({ endsAt: e.target.value })} className={inputClass} />
              </div>
            </div>
            <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
              <div className="min-w-0">
                <label htmlFor="ann-link" className={lbl}>Link (optional, http or https)</label>
                <input id="ann-link" type="url" maxLength={MAX_LINK} value={form.linkUrl} placeholder="https://" onChange={(e) => set({ linkUrl: e.target.value })} className={inputClass} />
              </div>
              <div className="min-w-0">
                <label htmlFor="ann-label-en" className={lbl}>English link label</label>
                <input id="ann-label-en" type="text" lang="en" maxLength={MAX_LABEL} value={form.labelEn} placeholder="Open" onChange={(e) => set({ labelEn: e.target.value })} className={inputClass} />
              </div>
              <div className="min-w-0">
                <label htmlFor="ann-label-my" className={lbl}>Myanmar link label</label>
                <input id="ann-label-my" type="text" lang="my" maxLength={MAX_LABEL} value={form.labelMy} placeholder="Open" onChange={(e) => set({ labelMy: e.target.value })} className={inputClass} />
              </div>
            </div>
            <div>
              <div className={lbl}>Shown to these plans</div>
              <div className="flex flex-wrap gap-4">
                {PLANS.map((plan) => (
                  <label key={plan} className="flex items-center gap-2 text-sm text-ink">
                    <input type="checkbox" checked={form.plans.includes(plan)} onChange={() => togglePlan(plan)} className="w-4 h-4 accent-jade-fill" />
                    {planLabel(plan)}
                  </label>
                ))}
              </div>
            </div>
            <div>
              <div className={lbl}>Preview</div>
              <div className="grid grid-cols-1 lg:grid-cols-2 gap-3">
                <BannerPreview caption lang="en" style={form.style} text={form.textEn} linkUrl={form.linkUrl} label={form.labelEn} />
                <BannerPreview caption lang="my" style={form.style} text={form.textMy} linkUrl={form.linkUrl} label={form.labelMy} />
              </div>
            </div>
          </fieldset>
          <ErrorBox lines={formErrors} />
        </Modal>
      )}

      {deleting && (
        <ConfirmDialog
          title="Delete this announcement?"
          confirmLabel="Delete"
          busy={busy}
          onCancel={() => setDeleting(null)}
          onConfirm={confirmDelete}
          message={<p className="break-words">&ldquo;{deleting.text_en}&rdquo; will be removed for good.</p>}
        />
      )}
    </div>
  );
};

export default Announcements;

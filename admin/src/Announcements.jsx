import { useState, useEffect, useCallback } from 'react';
import { Plus, Edit2, Trash2, Save } from 'lucide-react';
import { apiRequest, errorMessage } from './api';
import { ConfirmDialog } from './ui';
import { Badge, Button, Card, ErrorState, IconButton, Modal, Segmented, cx, labelClass, inputClass, textAreaClass } from './kit';
import { PLANS, planLabel } from './planLabels';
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

const fmtWhen = (iso) => (iso ? new Date(iso).toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' }) : 'no end');

const statusOf = (a, now) => {
  if (new Date(a.starts_at) > now) return 'scheduled';
  if (a.ends_at && new Date(a.ends_at) <= now) return 'ended';
  return 'live';
};
const SECTIONS = [['live', 'Live'], ['scheduled', 'Scheduled'], ['ended', 'Ended']];

const STYLE_BOX = {
  info: 'bg-blue-container text-blue',
  warning: 'bg-gold-container text-gold',
};

/** One announcement as the app shows it in one language. */
const BannerPreview = ({ lang, style, text, linkUrl, label }) => (
  <div className={`p-3 rounded-xl text-sm ${STYLE_BOX[style] ?? STYLE_BOX.info}`}>
    <div className="text-[10px] font-bold uppercase tracking-wider opacity-70 mb-1">{lang === 'en' ? 'English' : 'Myanmar'}</div>
    <div lang={lang} className="break-words whitespace-pre-wrap">{text || '\u2026'}</div>
    {linkUrl && <div className="mt-1.5 text-xs font-bold underline">{label || 'Open'}</div>}
  </div>
);

const Row = ({ a, status, writable, onEdit, onDelete }) => (
  <div className="p-4 border-t border-line-soft first:border-t-0">
    <div className="flex items-start justify-between gap-3 mb-3">
      <div className="min-w-0 text-xs text-muted break-words">
        <span className="font-bold text-body">{fmtWhen(a.starts_at)}</span> to <span className="font-bold text-body">{fmtWhen(a.ends_at)}</span>
        {' \u00b7 '}{a.style}{' \u00b7 '}{a.plans.map(planLabel).join(', ')}
        {status === 'live' && <Badge tone="jade" className="ml-2">Live now</Badge>}
      </div>
      {writable && (
        <div className="flex gap-2 flex-shrink-0">
          <IconButton size="sm" icon={Edit2} label="Edit announcement" onClick={() => onEdit(a)} />
          <IconButton size="sm" icon={Trash2} label="Delete announcement" onClick={() => onDelete(a)} className="[&>svg]:text-red" />
        </div>
      )}
    </div>
    <div className="grid grid-cols-1 lg:grid-cols-2 gap-3">
      <BannerPreview lang="en" style={a.style} text={a.text_en} linkUrl={a.link_url} label={a.link_label_en} />
      <BannerPreview lang="my" style={a.style} text={a.text_my} linkUrl={a.link_url} label={a.link_label_my} />
    </div>
  </div>
);
const Announcements = ({ token, writable }) => {
  const [items, setItems] = useState(null);
  const [loadError, setLoadError] = useState(null);
  const [form, setForm] = useState(null);          // the create/edit form, or null
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState(null);    // { errors, notice } for the page
  const [formErrors, setFormErrors] = useState(null);
  const [deleting, setDeleting] = useState(null);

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
  }, [load]);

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

  return (
    <div className="flex flex-col gap-4">
      <Card
        title="Announcements"
        actions={writable && !form && (
          <Button variant="primary" icon={Plus} onClick={() => { setForm(emptyForm()); setFormErrors(null); setMessage(null); }}>
            New announcement
          </Button>
        )}
      >
        <p className="m-0 -mt-2 text-[13px] text-muted">
          A banner signed-in users see in the app during its time window. If several are live, the newest one shows. Changes show in the app the next time it starts or comes back to the front.
        </p>

        <ErrorBox lines={message?.errors} />
        <NoticeBox text={message?.notice} />

        {loadError && <ErrorState title="Couldn't load this" text={loadError} onRetry={load} />}

        {items && items.length === 0 && <p className="m-0 text-sm text-muted">No announcements yet.</p>}
        {items && SECTIONS.map(([status, title]) => {
          const rows = items.filter((a) => statusOf(a, now) === status);
          if (rows.length === 0) return null;
          return (
            <div key={status}>
              <h3 className="m-0 mb-2 text-sm font-extrabold text-ink">{title} <span className="text-muted font-semibold">({rows.length})</span></h3>
              <div className="rounded-xl border border-line-soft overflow-hidden">
                {rows.map((a) => <Row key={a.id} a={a} status={status} writable={writable} onEdit={(x) => { setForm(toForm(x)); setFormErrors(null); setMessage(null); }} onDelete={setDeleting} />)}
              </div>
            </div>
          );
        })}
      </Card>

      {form && (
        <Modal
          title={form.id ? 'Edit announcement' : 'New announcement'}
          size="lg"
          closeOnBackdrop={false}
          onClose={busy ? () => {} : () => setForm(null)}
          footer={(
            <>
              <Button onClick={() => setForm(null)} disabled={busy}>Cancel</Button>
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
                <BannerPreview lang="en" style={form.style} text={form.textEn} linkUrl={form.linkUrl} label={form.labelEn} />
                <BannerPreview lang="my" style={form.style} text={form.textMy} linkUrl={form.linkUrl} label={form.labelMy} />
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

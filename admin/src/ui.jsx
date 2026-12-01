import { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { AlertTriangle, CheckCircle, Info, RefreshCw, X } from 'lucide-react';
import { errorMessage, fmtKs, getPaymentPreview, parseAmount } from './api';

const NOTICE_SECONDS = 5;   // success and info notices fade after this; errors stay until closed
const MAX_NOTICES = 4;      // the oldest goes first

// ─── Confirm dialog (in-page, replaces the browser's confirm box) ────────────────────────
// Always rendered in a portal: the modals around it are animated, which would otherwise anchor it to them.
export const ConfirmDialog = ({ title, message, confirmLabel = 'Confirm', tone = 'danger', busy = false, onConfirm, onCancel }) => {
  useEffect(() => {
    const onKey = (e) => {
      if (e.key === 'Escape' && !busy) onCancel();
    };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [busy, onCancel]);

  return createPortal(
    <div className="fixed inset-0 bg-black/70 backdrop-blur-sm flex items-center justify-center z-[80] animate-fadeIn p-4" onClick={busy ? undefined : onCancel}>
      <div
        role="alertdialog"
        aria-modal="true"
        className="bg-gradient-to-br from-slate-800 to-slate-700 rounded-2xl p-6 md:p-8 max-w-md w-full max-h-[calc(100dvh-2rem)] flex flex-col border border-white/10 shadow-2xl animate-slideIn"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-start gap-3 mb-4 flex-1 min-h-0 overflow-y-auto">
          <div className={`w-10 h-10 rounded-xl flex items-center justify-center flex-shrink-0 ${tone === 'danger' ? 'bg-red-500/15' : 'bg-amber-500/15'}`}>
            <AlertTriangle size={20} className={tone === 'danger' ? 'text-red-400' : 'text-amber-400'} />
          </div>
          <div className="min-w-0 flex flex-col min-h-0">
            <h2 className="text-lg font-bold text-slate-100 mb-1">{title}</h2>
            <div className="text-sm text-slate-300 leading-relaxed">{message}</div>
          </div>
        </div>
        <div className="flex gap-3 mt-6 flex-shrink-0">
          <button
            onClick={onCancel}
            disabled={busy}
            className="flex-1 p-3 bg-slate-500/20 border border-slate-500/30 rounded-xl text-slate-300 text-sm font-semibold hover:bg-slate-500/30 transition-colors disabled:opacity-50"
          >
            Cancel
          </button>
          <button
            onClick={onConfirm}
            disabled={busy}
            autoFocus
            className={`flex-1 p-3 rounded-xl text-white text-sm font-semibold flex items-center justify-center gap-2 transition-colors disabled:opacity-60 ${tone === 'danger' ? 'bg-red-500 hover:bg-red-600' : 'bg-amber-500 hover:bg-amber-600'}`}
          >
            {busy && <RefreshCw size={14} className="animate-spin" />}
            {confirmLabel}
          </button>
        </div>
      </div>
    </div>,
    document.body,
  );
};

// ─── Notices (success / info / error) ─────────────────────────────────────────
const NoticeContext = createContext(null);

const NOTICE_STYLE = {
  success: { box: 'border-emerald-500/20 text-emerald-300', Icon: CheckCircle },
  info: { box: 'border-blue-500/20 text-blue-300', Icon: Info },
  error: { box: 'border-red-500/20 text-red-300', Icon: AlertTriangle },
};

const NoticeItem = ({ notice, onClose }) => {
  const { id, kind, text } = notice;
  const { box, Icon } = NOTICE_STYLE[kind] || NOTICE_STYLE.info;

  useEffect(() => {
    if (kind === 'error') return undefined;
    const timer = setTimeout(() => onClose(id), NOTICE_SECONDS * 1000);
    return () => clearTimeout(timer);
  }, [id, kind, onClose]);   // onClose is stable, so a re-render never restarts the timer

  return (
    <div
      role={kind === 'error' ? 'alert' : 'status'}
      className={`pointer-events-auto flex items-start gap-3 p-3 rounded-xl border bg-slate-900 shadow-xl text-sm animate-fadeIn ${box}`}
    >
      <Icon size={16} className="flex-shrink-0 mt-0.5" />
      <div className="flex-1 break-words">{text}</div>
      <button onClick={() => onClose(id)} aria-label="Close" className="flex-shrink-0 opacity-70 hover:opacity-100 transition-opacity">
        <X size={14} />
      </button>
    </div>
  );
};

export const NoticeProvider = ({ children }) => {
  const [notices, setNotices] = useState([]);
  const nextId = useRef(1);

  const notify = useCallback((kind, text) => {
    const id = nextId.current++;
    setNotices((list) => [...list, { id, kind, text }].slice(-MAX_NOTICES));
  }, []);
  const close = useCallback((id) => setNotices((list) => list.filter((n) => n.id !== id)), []);

  return (
    <NoticeContext.Provider value={notify}>
      {children}
      {createPortal(
        <div className="fixed z-[90] top-4 left-4 right-4 sm:top-auto sm:bottom-4 sm:left-auto sm:w-96 flex flex-col gap-2 pointer-events-none">
          {notices.map((n) => (
            <NoticeItem key={n.id} notice={n} onClose={close} />
          ))}
        </div>,
        document.body,
      )}
    </NoticeContext.Provider>
  );
};

// eslint-disable-next-line react-refresh/only-export-components
export const useNotify = () => {
  const notify = useContext(NoticeContext);
  if (!notify) throw new Error('useNotify needs a NoticeProvider');
  return notify;
};

// ─── Confirm provider: askConfirm(options) => Promise<boolean> ────────────────
const ConfirmContext = createContext(null);

export const ConfirmProvider = ({ children }) => {
  const notify = useNotify();
  const [dialog, setDialog] = useState(null);   // { options, busy }
  const openRef = useRef(false);
  const resolveRef = useRef(null);

  const finish = useCallback((result) => {
    const resolve = resolveRef.current;
    resolveRef.current = null;
    openRef.current = false;
    setDialog(null);
    if (resolve) resolve(result);
  }, []);

  const askConfirm = useCallback((options) => {
    if (openRef.current) return Promise.resolve(false);   // one confirm at a time
    openRef.current = true;
    return new Promise((resolve) => {
      resolveRef.current = resolve;
      setDialog({ options, busy: false });
    });
  }, []);

  const onConfirm = useCallback(async () => {
    const run = dialog?.options.run;
    if (!run) { finish(true); return; }
    setDialog((d) => (d ? { ...d, busy: true } : d));
    try {
      await run();
      finish(true);
    } catch (err) {
      finish(false);
      notify('error', errorMessage(err, dialog?.options.errorText || 'Something went wrong'));
    }
  }, [dialog, finish, notify]);

  const onCancel = useCallback(() => finish(false), [finish]);

  return (
    <ConfirmContext.Provider value={askConfirm}>
      {children}
      {dialog && (
        <ConfirmDialog
          title={dialog.options.title}
          message={dialog.options.message}
          confirmLabel={dialog.options.confirmLabel}
          tone={dialog.options.tone}
          busy={dialog.busy}
          onConfirm={onConfirm}
          onCancel={onCancel}
        />
      )}
    </ConfirmContext.Provider>
  );
};

// eslint-disable-next-line react-refresh/only-export-components
export const useConfirm = () => {
  const askConfirm = useContext(ConfirmContext);
  if (!askConfirm) throw new Error('useConfirm needs a ConfirmProvider');
  return askConfirm;
};

// ─── "Amount received" box (plan editor and the grant dialog) ────────────────────────────
const REASON_TEXT = {
  free: 'plan set to Free',
  ended: 'the end date has passed',
  lower_plan: 'a lower plan',
  no_end_date: 'no end date',
  no_time_added: 'no time added',
  too_long: 'longer than a payment can hold',
};

/**
 * The optional "Amount received (Ks)" field. `value` is the text, `onChange(text)` updates it (the parent reads it
 * with parseAmount). The hint under it asks the server what an empty box would record for `plan` ending at
 * `expiresAt` (ISO; null while there is no usable date), refreshed when either changes. A preview that fails (a
 * moderator's 403, the network) just hides the hint; it never blocks saving. `idleHint` shows while there is no date.
 */
export const AmountReceivedField = ({ token, userId, plan, expiresAt, value, onChange, disabled = false, idleHint = null, id }) => {
  const [touched, setTouched] = useState(false);
  const [preview, setPreview] = useState(null);

  useEffect(() => {
    // Without a date the server can still say a plan is lower than the one the person has (nothing is recorded).
    // Wait for the typing to settle, and drop an answer that is no longer for the current plan and date.
    const ctrl = new AbortController();
    const timer = setTimeout(() => {
      getPaymentPreview(token, { user_id: userId, plan, expires_at: expiresAt }, ctrl.signal)
        .then((p) => { if (!ctrl.signal.aborted) setPreview({ ...p, plan, expiresAt }); })
        .catch(() => { if (!ctrl.signal.aborted) setPreview(null); });
    }, 350);
    return () => { clearTimeout(timer); ctrl.abort(); };
  }, [token, userId, plan, expiresAt]);

  const { value: amount, problem } = parseAmount(value);
  const current = preview && preview.plan === plan && (preview.expiresAt ?? null) === (expiresAt ?? null) ? preview : null;

  let hint = null;
  let tone = 'text-slate-400';
  if (problem && (touched || value.trim() !== '')) {
    hint = problem;
    tone = 'text-amber-400';
  } else if (amount === 0) {
    hint = 'Recorded as free.';
  } else if (amount === null && !expiresAt) {
    hint = current && current.reason === 'lower_plan'
      ? `Nothing will be recorded (${REASON_TEXT.lower_plan}). Type an amount if money came in.`
      : idleHint;
  } else if (amount === null && current) {
    if (current.records) {
      hint = `Empty = list price: ${fmtKs(current.amount_mmk)} (${current.months} ${current.months === 1 ? 'month' : 'months'})`;
    } else {
      hint = `Nothing will be recorded (${REASON_TEXT[current.reason] ?? 'no payment due'}). Type an amount if money came in.`;
    }
  }

  const hintId = `${id}-hint`;
  return (
    <div className="space-y-2">
      <label className="block text-slate-300 text-sm font-semibold" htmlFor={id}>Amount received (Ks)</label>
      <input id={id} type="text" inputMode="numeric" autoComplete="off" placeholder="Optional" value={value} disabled={disabled}
        onChange={(e) => onChange(e.target.value)} onBlur={() => setTouched(true)}
        aria-invalid={problem ? 'true' : undefined} aria-describedby={hint ? hintId : undefined}
        className="w-full px-4 py-3 bg-slate-800/50 border border-slate-600/30 rounded-xl text-slate-100 text-sm outline-none focus:border-blue-500 disabled:opacity-50" />
      {hint && <div id={hintId} role={problem ? 'alert' : undefined} className={`text-xs break-words ${tone}`}>{hint}</div>}
    </div>
  );
};

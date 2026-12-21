import { createContext, useCallback, useContext, useEffect, useId, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { AlertTriangle, Check, Info, X } from 'lucide-react';
import { errorMessage, fmtKs, getPaymentPreview, parseAmount } from './api';
import { Button } from './kit/Button';
import { secondsLeft, undoLabel } from './toastShared';
import { TextField } from './kit/TextField';

const NOTICE_SECONDS = 5;   // success and info notices fade after this; errors stay until closed
const MAX_NOTICES = 4;      // the oldest goes first

// ─── Confirm dialog (in-page, replaces the browser's confirm box) ────────────────────────
// Always rendered in a portal: the modals around it are animated, which would otherwise anchor it to them.
export const ConfirmDialog = ({ title, message, confirmLabel = 'Confirm', cancelLabel = 'Cancel', tone = 'danger', busy = false, onConfirm, onCancel }) => {
  useEffect(() => {
    const onKey = (e) => {
      if (e.key === 'Escape' && !busy) onCancel();
    };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [busy, onCancel]);

  // Whatever had focus when the box opened gets it back when the box closes (read at first render, before autoFocus moves it).
  const [opener] = useState(() => document.activeElement);
  useEffect(() => () => {
    // A click on a pop-up's dark backdrop leaves focus on the page body: then focus goes to the pop-up behind instead.
    const back = opener && opener !== document.body && opener.isConnected ? opener : [...document.querySelectorAll('[role="dialog"]')].pop();
    if (back && typeof back.focus === 'function') back.focus();
  }, [opener]);

  // Tab stays on the box's own buttons.
  const keepTabInside = (e) => {
    if (e.key !== 'Tab') return;
    const buttons = [...e.currentTarget.querySelectorAll('button:not([disabled])')];
    if (!buttons.length) { e.preventDefault(); return; }
    const first = buttons[0];
    const last = buttons[buttons.length - 1];
    const here = document.activeElement;
    if (e.shiftKey && (here === first || !buttons.includes(here))) { e.preventDefault(); last.focus(); }
    else if (!e.shiftKey && (here === last || !buttons.includes(here))) { e.preventDefault(); first.focus(); }
  };

  const titleId = useId();
  const messageId = useId();
  const danger = tone === 'danger';

  return createPortal(
    <div className="fixed inset-0 bg-[rgba(16,24,21,0.45)] flex items-center justify-center z-[80] animate-fadeIn p-4" onClick={busy ? undefined : onCancel}>
      <div
        role="alertdialog"
        aria-modal="true"
        aria-labelledby={titleId}
        aria-describedby={messageId}
        className="bg-card text-ink border border-line rounded-[20px] p-6 max-w-[440px] w-full box-border max-h-[calc(100dvh-2rem)] flex flex-col gap-[18px] shadow-[0_24px_60px_rgba(16,24,21,0.25)] animate-slideIn"
        onClick={(e) => e.stopPropagation()}
        onKeyDown={keepTabInside}
      >
        <div className="flex items-start gap-3.5 flex-1 min-h-0 overflow-y-auto">
          <div className={`w-10 h-10 rounded-xl flex items-center justify-center flex-shrink-0 ${danger ? 'bg-red-container text-red' : 'bg-gold-container text-gold'}`}>
            <AlertTriangle size={20} />
          </div>
          <div className="min-w-0 flex flex-col gap-1.5 min-h-0">
            <h2 id={titleId} className="m-0 text-[17px] font-extrabold text-ink break-words">{title}</h2>
            <div id={messageId} className="text-sm text-body leading-[1.55] break-words">{message}</div>
          </div>
        </div>
        <div className="flex flex-wrap justify-end gap-2 flex-shrink-0">
          <Button onClick={onCancel} disabled={busy}>{cancelLabel}</Button>
          <Button variant={danger ? 'danger' : 'primary'} onClick={onConfirm} busy={busy} autoFocus>
            {confirmLabel}
          </Button>
        </div>
      </div>
    </div>,
    document.body,
  );
};

// ─── Notices (success / info / error) ─────────────────────────────────────────
const NoticeContext = createContext(null);

// Toasts are dark in both modes (Toasts.dc.html); the small round icon carries the tone.
const NOTICE_STYLE = {
  success: { chip: 'bg-jade-container text-jade', Icon: Check },
  info: { chip: 'bg-blue-container text-blue', Icon: Info },
  error: { chip: 'bg-red-container text-red', Icon: AlertTriangle },
};

const NoticeItem = ({ notice, onClose }) => {
  const { id, kind, text, action, until } = notice;
  const { chip, Icon } = NOTICE_STYLE[kind] || NOTICE_STYLE.info;
  const [left, setLeft] = useState(() => (until ? secondsLeft(until) : null));

  useEffect(() => {
    if (until) return undefined;   // a toast with an Undo window lives for that window instead
    if (kind === 'error') return undefined;
    const timer = setTimeout(() => onClose(id), NOTICE_SECONDS * 1000);
    return () => clearTimeout(timer);
  }, [id, kind, until, onClose]);   // onClose is stable, so a re-render never restarts the timer

  // The Undo count ticks each second and the toast closes when the window ends.
  useEffect(() => {
    if (!until) return undefined;
    const tick = () => {
      const s = secondsLeft(until);
      if (s <= 0) onClose(id);
      else setLeft(s);
    };
    tick();
    const timer = setInterval(tick, 1000);
    return () => clearInterval(timer);
  }, [id, until, onClose]);

  const undo = () => {
    onClose(id);
    if (action && typeof action.onClick === 'function') action.onClick();
  };

  return (
    <div
      role={kind === 'error' ? 'alert' : 'status'}
      className="pointer-events-auto flex items-start gap-2.5 px-3.5 py-3 rounded-[14px] bg-toast text-on-toast shadow-[0_10px_30px_rgba(16,24,21,0.25)] text-sm leading-[1.45] animate-fadeIn"
    >
      <span className={`flex-shrink-0 w-[22px] h-[22px] rounded-full inline-flex items-center justify-center ${chip}`}>
        <Icon size={13} strokeWidth={2.5} aria-hidden="true" />
      </span>
      <div className="flex-1 min-w-0 break-words">{text}</div>
      {action && (
        <button type="button" onClick={undo} className="flex-shrink-0 p-0 border-0 bg-transparent font-bold text-toast-accent hover:underline cursor-pointer">
          {undoLabel(action.label, until ? left : null)}
        </button>
      )}
      <button onClick={() => onClose(id)} aria-label="Close" className="flex-shrink-0 p-0 border-0 bg-transparent text-on-toast/70 hover:text-on-toast transition-colors">
        <X size={16} />
      </button>
    </div>
  );
};

export const NoticeProvider = ({ children }) => {
  const [notices, setNotices] = useState([]);
  const nextId = useRef(1);

  // `options` is optional: { action: { label, onClick }, until } adds a button ("Undo · 8") that counts down to `until`.
  const notify = useCallback((kind, text, options) => {
    const id = nextId.current++;
    const extra = options && typeof options === 'object' ? { action: options.action, until: options.until } : {};
    setNotices((list) => [...list, { id, kind, text, ...extra }].slice(-MAX_NOTICES));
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
          cancelLabel={dialog.options.cancelLabel}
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
  let tone = 'text-muted';
  if (problem && (touched || value.trim() !== '')) {
    hint = problem;
    tone = 'text-gold';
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
    <div className="flex flex-col gap-1.5">
      <TextField id={id} label="Amount received" suffix="Ks" inputMode="numeric" autoComplete="off" placeholder="Optional" value={value} disabled={disabled}
        onChange={(e) => onChange(e.target.value)} onBlur={() => setTouched(true)}
        aria-invalid={problem ? 'true' : undefined} aria-describedby={hint ? hintId : undefined} />
      {hint && <div id={hintId} role={problem ? 'alert' : undefined} className={`text-xs break-words ${tone}`}>{hint}</div>}
    </div>
  );
};

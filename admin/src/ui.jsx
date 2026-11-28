import { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { AlertTriangle, CheckCircle, Info, RefreshCw, X } from 'lucide-react';
import { errorMessage } from './api';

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
        <div className="flex items-start gap-3 mb-4 min-h-0">
          <div className={`w-10 h-10 rounded-xl flex items-center justify-center flex-shrink-0 ${tone === 'danger' ? 'bg-red-500/15' : 'bg-amber-500/15'}`}>
            <AlertTriangle size={20} className={tone === 'danger' ? 'text-red-400' : 'text-amber-400'} />
          </div>
          <div className="min-w-0 flex flex-col min-h-0 max-h-full">
            <h2 className="text-lg font-bold text-slate-100 mb-1">{title}</h2>
            <div className="text-sm text-slate-300 leading-relaxed overflow-y-auto min-h-0">{message}</div>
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

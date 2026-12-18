import { useEffect, useId, useRef } from 'react';
import { createPortal } from 'react-dom';
import { X } from 'lucide-react';
import { cx } from './cx';
import { IconButton } from './IconButton';

const SIZE = {
  sm: 'max-w-[440px]',
  md: 'max-w-[560px]',
  lg: 'max-w-[720px]',
};

const FOCUSABLE = 'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

/**
 * A pop-up in a portal. Escape (and the X, and a click on the dark backdrop) calls `onClose`; with
 * `closeOnBackdrop={false}` neither the backdrop nor Escape closes it. Focus moves into it
 * when it opens, Tab stays inside it, and focus goes back to where it was when it closes. `footer` is the row of
 * buttons under the content; `size` is 'sm' | 'md' | 'lg'. Pass
 * `closeOnBackdrop={false}` for a form pop-up so a stray click outside doesn't lose what was typed.
 */
export const Modal = ({ title, onClose, footer, size = 'md', closeOnBackdrop = true, children }) => {
  const panelRef = useRef(null);
  const titleId = useId();

  useEffect(() => {
    const previous = document.activeElement;
    const panel = panelRef.current;
    // An autoFocus field inside has already taken focus; otherwise the panel itself gets it.
    if (panel && !panel.contains(document.activeElement)) panel.focus();
    return () => {
      if (previous && typeof previous.focus === 'function' && document.contains(previous)) previous.focus();
    };
  }, []);

  // React keydown events bubble through portals, so a ConfirmDialog rendered as a child of this Modal would reach
  // this handler. Ignore keys from anywhere outside this panel's own DOM so the confirm box keeps its keys.
  const onKeyDown = (e) => {
    if (!panelRef.current || !panelRef.current.contains(e.target)) return;
    if (e.key === 'Escape') {
      // A pop-up that ignores the backdrop protects typed input, so Escape leaves it open too (X and Cancel close it).
      if (!closeOnBackdrop) return;
      e.stopPropagation();
      onClose();
      return;
    }
    if (e.key !== 'Tab') return;
    const items = Array.from(panelRef.current.querySelectorAll(FOCUSABLE));
    if (items.length === 0) {
      e.preventDefault();
      return;
    }
    const first = items[0];
    const last = items[items.length - 1];
    if (e.shiftKey && (document.activeElement === first || document.activeElement === panelRef.current)) {
      e.preventDefault();
      last.focus();
    } else if (!e.shiftKey && document.activeElement === last) {
      e.preventDefault();
      first.focus();
    }
  };

  return createPortal(
    <div
      className="fixed inset-0 z-[70] flex items-center justify-center p-4 bg-[rgba(16,24,21,0.45)] animate-fadeIn"
      onMouseDown={(e) => { if (closeOnBackdrop && e.target === e.currentTarget) onClose(); }}
    >
      <div
        ref={panelRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        tabIndex={-1}
        onKeyDown={onKeyDown}
        className={cx(
          'w-full box-border bg-card text-ink border border-line rounded-[20px] flex flex-col gap-[18px] p-6',
          'max-h-[calc(100dvh-2rem)] shadow-[0_24px_60px_rgba(16,24,21,0.25)] focus:outline-none',
          SIZE[size] || SIZE.md,
        )}
      >
        <div className="flex items-start justify-between gap-3 flex-shrink-0">
          <h2 id={titleId} className="m-0 min-w-0 text-[17px] font-extrabold break-words">{title}</h2>
          <IconButton label="Close" icon={X} size="sm" onClick={onClose} />
        </div>
        <div className="min-h-0 overflow-y-auto flex flex-col gap-4 text-sm text-body leading-relaxed">{children}</div>
        {footer && <div className="flex flex-wrap items-center justify-end gap-2 flex-shrink-0">{footer}</div>}
      </div>
    </div>,
    document.body,
  );
};

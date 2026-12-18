import { useCallback, useEffect, useId, useLayoutEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { MoreHorizontal } from 'lucide-react';
import { cx } from './cx';

const WIDTH = 200;
const GAP = 6;

/**
 * A round "more" icon button that opens a short menu of actions. `label` names the button for screen readers
 * ("More for Server hosting"). `items` is [{ key, label, icon?, danger?, onSelect }]. The menu is placed with fixed
 * positioning from the button's box, so a table that scrolls sideways cannot clip it. It closes on Escape (focus goes
 * back to the button), on a press outside, on a scroll or a resize, and when an item is chosen. From the keyboard:
 * Enter, Space or the Down arrow opens it on the first item; Up and Down move; Home and End jump; Tab closes it.
 */
export const ActionMenu = ({ label, items, size = 'sm', className }) => {
  const [open, setOpen] = useState(false);
  const [pos, setPos] = useState(null);
  const buttonRef = useRef(null);
  const menuRef = useRef(null);
  const menuId = useId();

  const close = useCallback((refocus) => {
    setOpen(false);
    setPos(null);
    if (refocus) buttonRef.current?.focus();
  }, []);

  useLayoutEffect(() => {
    if (!open) return;
    const anchor = buttonRef.current;
    const menu = menuRef.current;
    if (!anchor || !menu) return;
    const r = anchor.getBoundingClientRect();
    const width = Math.min(WIDTH, window.innerWidth - 16);
    const left = Math.max(8, Math.min(r.right - width, window.innerWidth - width - 8));
    const below = r.bottom + GAP;
    const tall = menu.offsetHeight;
    const top = below + tall > window.innerHeight - 8 && r.top - GAP - tall > 8 ? r.top - GAP - tall : below;
    setPos({ top, left, width });
  }, [open]);

  // Once placed, the first item takes focus.
  const placed = pos !== null;
  useEffect(() => {
    if (open && placed) menuRef.current?.querySelector('[role="menuitem"]')?.focus();
  }, [open, placed]);

  useEffect(() => {
    if (!open) return undefined;
    const onScroll = (e) => { if (!menuRef.current?.contains(e.target)) close(false); };
    const onResize = () => close(false);
    // Escape inside the menu is handled by the menu's own onKeyDown (so it never reaches a pop-up around the button);
    // this catches Escape pressed while focus is elsewhere.
    const onKey = (e) => { if (e.key === 'Escape' && !menuRef.current?.contains(e.target)) close(true); };
    const onDown = (e) => {
      if (menuRef.current?.contains(e.target) || buttonRef.current?.contains(e.target)) return;
      close(false);
    };
    window.addEventListener('scroll', onScroll, true);
    window.addEventListener('resize', onResize);
    document.addEventListener('keydown', onKey);
    document.addEventListener('mousedown', onDown);
    return () => {
      window.removeEventListener('scroll', onScroll, true);
      window.removeEventListener('resize', onResize);
      document.removeEventListener('keydown', onKey);
      document.removeEventListener('mousedown', onDown);
    };
  }, [open, close]);

  const onMenuKey = (e) => {
    if (e.key === 'Escape') { e.stopPropagation(); close(true); return; }
    const nodes = [...menuRef.current.querySelectorAll('[role="menuitem"]')];
    const at = nodes.indexOf(document.activeElement);
    if (e.key === 'ArrowDown') { e.preventDefault(); nodes[(at + 1) % nodes.length]?.focus(); }
    else if (e.key === 'ArrowUp') { e.preventDefault(); nodes[(at - 1 + nodes.length) % nodes.length]?.focus(); }
    else if (e.key === 'Home') { e.preventDefault(); nodes[0]?.focus(); }
    else if (e.key === 'End') { e.preventDefault(); nodes[nodes.length - 1]?.focus(); }
    else if (e.key === 'Tab') close(true);
  };

  if (!items || items.length === 0) return null;

  return (
    <>
      <button
        ref={buttonRef}
        type="button"
        aria-label={label}
        title={label}
        aria-haspopup="menu"
        aria-expanded={open}
        aria-controls={open ? menuId : undefined}
        onClick={() => (open ? close(false) : setOpen(true))}
        onKeyDown={(e) => { if (e.key === 'ArrowDown' && !open) { e.preventDefault(); setOpen(true); } }}
        className={cx(
          'inline-flex items-center justify-center flex-shrink-0 box-border rounded-full border border-outline bg-card text-ink transition-colors hover:bg-hover',
          'focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-jade',
          size === 'sm' ? 'h-8 w-8' : 'h-10 w-10',
          className,
        )}
      >
        <MoreHorizontal size={size === 'sm' ? 14 : 16} aria-hidden="true" />
      </button>
      {open && createPortal(
        <div
          ref={menuRef}
          id={menuId}
          role="menu"
          aria-label={label}
          onKeyDown={onMenuKey}
          style={pos ? { top: pos.top, left: pos.left, width: pos.width } : { top: 0, left: 0, width: WIDTH }}
          className={cx(
            'fixed z-[70] flex flex-col gap-0.5 p-1.5 rounded-2xl bg-card text-ink border border-line shadow-card box-border',
            !pos && 'opacity-0 pointer-events-none',
          )}
        >
          {items.map((item) => {
            const Icon = item.icon;
            return (
              <button
                key={item.key}
                type="button"
                role="menuitem"
                tabIndex={-1}
                onClick={() => { close(true); item.onSelect(); }}
                className={cx(
                  'flex items-center gap-2.5 w-full h-9 px-2.5 rounded-xl border-0 bg-transparent text-left text-sm font-semibold cursor-pointer hover:bg-hover focus-visible:bg-hover focus-visible:outline focus-visible:outline-2 focus-visible:outline-jade',
                  item.danger ? 'text-red' : 'text-ink',
                )}
              >
                {Icon && <Icon size={15} aria-hidden="true" className="flex-shrink-0" />}
                <span className="min-w-0 break-words">{item.label}</span>
              </button>
            );
          })}
        </div>,
        document.body,
      )}
    </>
  );
};

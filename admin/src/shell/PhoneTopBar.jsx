import { useEffect, useRef } from 'react';
import { Menu, Search } from 'lucide-react';
import { BrandMark } from './BrandMark';
import { NavPanel } from './Sidebar';

/** The bar across the top of a phone (under 768 px): mark, page title, search and the menu button. */
export const PhoneTopBar = ({ title, onOpenMenu, onOpenSearch }) => (
  <header className="md:hidden sticky top-0 z-30 flex items-center gap-2.5 h-14 pl-4 pr-3 bg-card border-b border-line">
    <BrandMark size={28} />
    <span className="flex-1 min-w-0 truncate text-[17px] font-extrabold text-ink">{title}</span>
    <button
      type="button"
      onClick={onOpenSearch}
      aria-label="Search"
      className="w-11 h-11 rounded-full inline-flex items-center justify-center bg-transparent border-0 text-ink hover:bg-hover cursor-pointer focus-visible:outline focus-visible:outline-2 focus-visible:outline-jade"
    >
      <Search size={20} aria-hidden="true" />
    </button>
    <button
      type="button"
      onClick={onOpenMenu}
      aria-label="Open menu"
      className="w-11 h-11 rounded-full inline-flex items-center justify-center bg-transparent border-0 text-ink hover:bg-hover cursor-pointer focus-visible:outline focus-visible:outline-2 focus-visible:outline-jade"
    >
      <Menu size={22} aria-hidden="true" />
    </button>
  </header>
);

const FOCUSABLE = 'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

const MenuDrawer = ({ onClose, onNavigate, onSignOut, ...panel }) => {
  const drawerRef = useRef(null);
  const closeRef = useRef(onClose);
  useEffect(() => { closeRef.current = onClose; });

  // Escape closes. Focus moves to the close button and goes back to the menu button afterwards.
  useEffect(() => {
    const before = document.activeElement;
    drawerRef.current?.querySelector('button[aria-label="Close menu"]')?.focus();
    const onKey = (e) => {
      if (e.key === 'Escape') { closeRef.current(); return; }
      if (e.key !== 'Tab') return;
      // Keep Tab inside the menu while it is open.
      const drawer = drawerRef.current;
      if (!drawer) return;
      const items = Array.from(drawer.querySelectorAll(FOCUSABLE));
      if (items.length === 0) { e.preventDefault(); return; }
      const first = items[0];
      const last = items[items.length - 1];
      const active = document.activeElement;
      if (!drawer.contains(active)) {
        e.preventDefault();
        (e.shiftKey ? last : first).focus();
      } else if (e.shiftKey && active === first) {
        e.preventDefault();
        last.focus();
      } else if (!e.shiftKey && active === last) {
        e.preventDefault();
        first.focus();
      }
    };
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('keydown', onKey);
      if (before && typeof before.focus === 'function') before.focus();
    };
  }, []);

  return (
    <div
      className="md:hidden fixed inset-0 z-50 bg-[rgba(16,24,21,0.45)] animate-fadeIn"
      onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}
    >
      <div
        ref={drawerRef}
        role="dialog"
        aria-modal="true"
        aria-label="Menu"
        className="absolute left-0 top-0 bottom-0 w-80 max-w-[88vw] bg-card rounded-r-3xl overflow-hidden"
      >
        <NavPanel
          {...panel}
          phone
          onClose={onClose}
          onNavigate={(id) => { onNavigate(id); onClose(); }}
          onSignOut={() => { onClose(); onSignOut(); }}
        />
      </div>
    </div>
  );
};

/** The phone's menu: the same navigation as the sidebar, in a panel that slides over the page. */
export const PhoneMenu = ({ open, ...props }) => (open ? <MenuDrawer {...props} /> : null);

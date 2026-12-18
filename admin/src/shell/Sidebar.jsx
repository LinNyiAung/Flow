import { LogOut, Search, X } from 'lucide-react';
import { roleText } from '../nav';
import { cx } from '../kit';
import { BrandMark } from './BrandMark';
import { ThemeSwitch } from './ThemeSwitch';

const initialsOf = (name) => {
  const parts = String(name || '').trim().split(/\s+/).filter(Boolean);
  if (parts.length === 0) return '?';
  return parts.slice(0, 2).map((p) => Array.from(p)[0]).join('').toUpperCase();
};

const NavRow = ({ item, active, badge, phone, onNavigate }) => {
  const Icon = item.icon;
  return (
    <button
      type="button"
      onClick={() => onNavigate(item.id)}
      aria-current={active ? 'page' : undefined}
      className={cx(
        'w-full flex items-center text-left border-0 transition-colors cursor-pointer',
        'focus-visible:outline focus-visible:outline-2 focus-visible:outline-jade',
        phone ? 'h-10 gap-3 px-3 rounded-xl text-[15px]' : 'h-8 gap-2.5 px-2.5 rounded-[10px] text-sm',
        active ? 'bg-jade-container text-jade font-bold' : 'bg-transparent text-body font-semibold hover:bg-hover',
      )}
    >
      <Icon size={phone ? 20 : 18} aria-hidden="true" className="flex-shrink-0" />
      <span className="flex-1 min-w-0 truncate">{item.label}</span>
      {badge > 0 && (
        <span
          aria-label={`${badge} pending`}
          className="min-w-[22px] h-5 px-1.5 box-border rounded-full bg-gold-container text-gold text-xs font-extrabold inline-flex items-center justify-center"
        >
          {badge > 99 ? '99+' : badge}
        </span>
      )}
    </button>
  );
};

/**
 * The navigation itself, used by the desktop sidebar and the phone menu. `groups` is navFor(role); `badges` maps a
 * tab id to a count shown on its row (the pending upgrade requests). `phone` makes the rows bigger, adds a close
 * button and drops the search box (the phone's top bar has the search button).
 */
export const NavPanel = ({
  groups, activeId, badges = {}, onNavigate, onOpenSearch, shortcut = 'Ctrl K',
  admin, themeChoice, onThemeChange, onSignOut, phone = false, onClose,
}) => {
  const adminName = admin?.name || admin?.email || 'Admin';
  const settingsActive = activeId === 'settings';

  return (
    <nav
      aria-label="Admin"
      className={cx('h-full box-border bg-card flex flex-col', phone ? 'gap-3.5 px-3 py-4' : 'gap-[18px] pt-5 pb-4 px-3.5')}
    >
      <div className="flex items-center gap-2.5 px-1.5">
        <button
          type="button"
          onClick={() => onNavigate('overview')}
          aria-label="Toe Pwar Admin, go to Overview"
          className="flex-1 min-w-0 flex items-center gap-2.5 p-0 bg-transparent border-0 text-left cursor-pointer rounded-lg focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-jade"
        >
          <BrandMark size={36} />
          <span className="flex-1 flex flex-col leading-tight">
            <span className="text-base font-extrabold text-ink tracking-tight">Toe Pwar</span>
            <span className="text-xs font-semibold text-muted">Admin</span>
          </span>
        </button>
        {phone && (
          <button
            type="button"
            onClick={onClose}
            aria-label="Close menu"
            className="w-11 h-11 inline-flex items-center justify-center rounded-full bg-transparent border-0 text-body hover:bg-hover cursor-pointer focus-visible:outline focus-visible:outline-2 focus-visible:outline-jade"
          >
            <X size={20} aria-hidden="true" />
          </button>
        )}
      </div>

      {!phone && (
        <button
          type="button"
          onClick={onOpenSearch}
          className="flex items-center gap-2.5 h-[38px] px-3 rounded-[19px] border border-outline bg-page text-muted text-sm text-left cursor-pointer hover:bg-hover focus-visible:outline focus-visible:outline-2 focus-visible:outline-jade"
        >
          <Search size={16} aria-hidden="true" className="flex-shrink-0" />
          <span className="flex-1">Search</span>
          <kbd className="font-sans text-[11px] font-bold px-1.5 py-0.5 rounded-md border border-line bg-card">{shortcut}</kbd>
        </button>
      )}

      <div className="flex-1 min-h-0 overflow-y-auto flex flex-col gap-3">
        {groups.map((g) => (
          <div key={g.title || 'top'} className="flex flex-col gap-0.5">
            {g.title && (
              <div className={cx('pb-1 text-[11px] font-extrabold tracking-[0.06em] uppercase text-muted', phone ? 'px-3' : 'px-2.5')}>
                {g.title}
              </div>
            )}
            {g.items.map((item) => (
              <NavRow key={item.id} item={item} active={item.id === activeId} badge={badges[item.id]} phone={phone} onNavigate={onNavigate} />
            ))}
          </div>
        ))}
      </div>

      <div className="flex flex-col gap-2">
        <ThemeSwitch choice={themeChoice} onChange={onThemeChange} compact={!phone} />
        <div className={cx('flex items-center gap-1 p-2.5 rounded-[14px] bg-page border', settingsActive ? 'border-jade' : 'border-line')}>
          {/* The name block is the way into Settings (the design has no separate Settings row). */}
          <button
            type="button"
            onClick={() => onNavigate('settings')}
            aria-label={`Settings, signed in as ${adminName}`}
            aria-current={settingsActive ? 'page' : undefined}
            className="flex-1 min-w-0 flex items-center gap-2.5 p-0 bg-transparent border-0 text-left cursor-pointer rounded-lg focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-jade"
          >
            <span
              aria-hidden="true"
              className="flex-shrink-0 w-[34px] h-[34px] rounded-full bg-jade-container text-jade inline-flex items-center justify-center text-[11px] font-extrabold"
            >
              {initialsOf(adminName)}
            </span>
            <span className="flex-1 min-w-0 flex flex-col">
              <span className="text-[13px] font-bold text-ink truncate">{adminName}</span>
              <span className="text-xs font-semibold text-muted truncate">{roleText(admin?.role)}</span>
            </span>
          </button>
          <button
            type="button"
            onClick={onSignOut}
            aria-label="Sign out"
            title="Sign out"
            className={cx(
              'inline-flex items-center justify-center rounded-full bg-transparent border-0 text-muted hover:bg-hover hover:text-ink cursor-pointer flex-shrink-0',
              'focus-visible:outline focus-visible:outline-2 focus-visible:outline-jade',
              phone ? 'w-11 h-11' : 'w-8 h-8',
            )}
          >
            <LogOut size={17} aria-hidden="true" />
          </button>
        </div>
      </div>
    </nav>
  );
};

/** The sidebar: fixed on the left from 768 px up, hidden on a phone (PhoneTopBar has the menu). */
export const Sidebar = (props) => (
  <aside className="hidden md:block fixed left-0 top-0 bottom-0 w-[248px] z-40 border-r border-line bg-card">
    <NavPanel {...props} />
  </aside>
);

import { useEffect, useMemo, useRef, useState } from 'react';
import { Search, User } from 'lucide-react';
import { searchUsers } from '../api';
import { matchPages, shortcutLabel } from '../search';
import { planLabel } from '../planLabels';
import { Badge, cx } from '../kit';

const PEOPLE_DEBOUNCE_MS = 300;
const PLAN_TONE = { free: 'blue', plus: 'gold', pro: 'jade' };

const GroupTitle = ({ children }) => (
  <div className="px-3 pt-2.5 pb-1 text-[11px] font-extrabold tracking-[0.06em] uppercase text-muted">{children}</div>
);

const Row = ({ id, active, icon, title, subtitle, badge, onActivate, onHover }) => {
  const Icon = icon;
  return (
    <div
      id={id}
      role="option"
      aria-selected={active}
      onClick={onActivate}
      onMouseMove={onHover}
      className={cx('flex items-center gap-3 px-3 py-2.5 rounded-[10px] cursor-pointer', active ? 'bg-jade-container' : 'bg-transparent')}
    >
      <span className={cx('w-8 h-8 rounded-lg border border-line text-body inline-flex items-center justify-center flex-shrink-0', active ? 'bg-card' : 'bg-page')}>
        <Icon size={16} aria-hidden="true" />
      </span>
      <span className="flex-1 min-w-0 flex flex-col">
        <b className="text-sm text-ink truncate">{title}</b>
        {subtitle && <span className="text-xs text-muted truncate">{subtitle}</span>}
      </span>
      {badge}
      {active && <span className="hidden md:inline text-xs text-muted flex-shrink-0">Enter ↵</span>}
    </div>
  );
};

// Mounted only while the palette is open, so its state starts fresh every time.
const PaletteBody = ({ token, pages, onClose, onOpenPage, onOpenUser }) => {
  const [query, setQuery] = useState('');
  const [active, setActive] = useState(0);
  // The people answer for one query; shown only while it still matches what is typed (a stale answer is ignored).
  const [people, setPeople] = useState({ query: '', items: [], failed: false });
  const inputRef = useRef(null);
  const listRef = useRef(null);

  const typed = query.trim();
  const wantPeople = typed.length >= 2;

  // People: the Users list's own request, after a pause in typing; an older request is cancelled by a newer one.
  useEffect(() => {
    if (typed.length < 2) return undefined;
    const controller = new AbortController();
    const timer = setTimeout(() => {
      searchUsers(token, typed, controller.signal)
        .then((data) => {
          if (controller.signal.aborted) return;
          setPeople({ query: typed, items: Array.isArray(data) ? data.slice(0, 8) : [], failed: false });
        })
        .catch((error) => {
          if (controller.signal.aborted || error?.name === 'AbortError') return;
          setPeople({ query: typed, items: [], failed: true });
        });
    }, PEOPLE_DEBOUNCE_MS);
    return () => { clearTimeout(timer); controller.abort(); };
  }, [token, typed]);

  // Focus goes to the box on open and back to where it was on close.
  useEffect(() => {
    const before = document.activeElement;
    inputRef.current?.focus();
    return () => { if (before && typeof before.focus === 'function') before.focus(); };
  }, []);

  const pageMatches = useMemo(() => matchPages(query, pages), [query, pages]);
  const answered = wantPeople && people.query === typed;
  const peopleItems = answered ? people.items : [];
  const searching = wantPeople && !answered;

  const entries = [
    ...peopleItems.map((user) => ({ key: `u-${user.id}`, kind: 'user', user })),
    ...pageMatches.map((page) => ({ key: `p-${page.id}`, kind: 'page', page })),
  ];
  const current = entries.length ? Math.min(active, entries.length - 1) : -1;

  useEffect(() => {
    if (current < 0) return;
    const el = listRef.current?.querySelector('[aria-selected="true"]');
    if (el && typeof el.scrollIntoView === 'function') el.scrollIntoView({ block: 'nearest' });
  }, [current, entries.length]);

  const choose = (entry) => {
    if (!entry) return;
    onClose();
    if (entry.kind === 'user') onOpenUser(entry.user);
    else onOpenPage(entry.page.id);
  };

  const onKeyDown = (e) => {
    if (e.key === 'Escape') {
      e.preventDefault();
      e.stopPropagation();
      onClose();
    } else if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault();
      if (!entries.length) return;
      const step = e.key === 'ArrowDown' ? 1 : -1;
      setActive((current + step + entries.length) % entries.length);
    } else if (e.key === 'Enter') {
      e.preventDefault();
      choose(entries[current]);
    } else if (e.key === 'Tab') {
      e.preventDefault(); // the box is the only thing to focus; keep focus from leaving the pop-up
    }
  };

  const optionId = (i) => `search-option-${i}`;
  const rowFor = (entry, i) => {
    const common = { id: optionId(i), active: i === current, onActivate: () => choose(entry), onHover: () => setActive(i) };
    if (entry.kind === 'user') {
      const u = entry.user;
      const plan = u.effective_plan ?? u.subscription_type ?? 'free';
      return (
        <Row
          key={entry.key}
          {...common}
          icon={User}
          title={u.name || u.email}
          subtitle={[u.email, u.suspended ? 'suspended' : ''].filter(Boolean).join(' · ')}
          badge={<Badge tone={PLAN_TONE[plan] || 'grey'}>{planLabel(plan)}</Badge>}
        />
      );
    }
    const p = entry.page;
    return <Row key={entry.key} {...common} icon={p.icon} title={p.label} subtitle={p.group || undefined} />;
  };

  return (
    <div
      className="fixed inset-0 z-[80] bg-[rgba(16,24,21,0.45)] animate-fadeIn"
      onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}
    >
      <div className="absolute left-0 right-0 top-4 md:top-24 flex justify-center px-3">
        <div
          role="dialog"
          aria-label="Search"
          aria-modal="true"
          onKeyDown={onKeyDown}
          className="w-full max-w-[640px] bg-card rounded-[20px] shadow-[0_24px_60px_rgba(16,24,21,0.25)] overflow-hidden"
        >
          <div className="flex items-center gap-2.5 px-[18px] py-3.5 border-b border-line">
            <Search size={20} aria-hidden="true" className="text-muted flex-shrink-0" />
            <input
              ref={inputRef}
              type="text"
              role="combobox"
              aria-label="Search"
              aria-expanded="true"
              aria-controls="search-results"
              aria-activedescendant={current >= 0 ? optionId(current) : undefined}
              autoComplete="off"
              spellCheck={false}
              placeholder="Search people and pages"
              value={query}
              onChange={(e) => { setQuery(e.target.value); setActive(0); }}
              className="flex-1 min-w-0 border-0 outline-none bg-transparent text-[17px] text-ink placeholder:text-muted/70"
            />
            <kbd className="font-sans text-xs font-bold text-muted px-1.5 py-[3px] border border-line rounded-md">Esc</kbd>
          </div>

          <div id="search-results" role="listbox" aria-label="Results" ref={listRef} className="p-1.5 flex flex-col max-h-[min(60vh,480px)] overflow-y-auto">
            {peopleItems.length > 0 && <GroupTitle>People</GroupTitle>}
            {peopleItems.map((user, i) => rowFor(entries[i], i))}
            {pageMatches.length > 0 && <GroupTitle>Pages and settings</GroupTitle>}
            {pageMatches.map((page, i) => rowFor(entries[peopleItems.length + i], peopleItems.length + i))}
            {searching && <div className="px-3 py-2.5 text-[13px] text-muted">Searching people…</div>}
            {answered && people.failed && <div role="alert" className="px-3 py-2.5 text-[13px] text-red">Could not search people.</div>}
            {entries.length === 0 && !searching && !(answered && people.failed) && (
              <div className="px-3 py-6 text-center text-sm text-muted">Nothing found for “{typed}”.</div>
            )}
          </div>

          <div className="hidden md:flex gap-4 px-[18px] py-2.5 border-t border-line text-xs text-muted">
            <span>↑ ↓ to move</span>
            <span>Enter to open</span>
            <span>{shortcutLabel(typeof navigator === 'undefined' ? '' : navigator.platform)} to search from anywhere</span>
          </div>
        </div>
      </div>
    </div>
  );
};

/**
 * Search everything (Ctrl K / ⌘ K). Pages match as you type; from 2 characters people are looked up with the Users
 * list's own request (`searchUsers`, token needed), after 300 ms of quiet, at most 8, and a late answer to an
 * older query is dropped. Arrow keys move, Enter opens, Escape closes. `onOpenUser` gets the people-list row.
 */
export const SearchPalette = ({ open, token, ...rest }) => (open ? <PaletteBody token={token} {...rest} /> : null);

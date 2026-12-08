import { useState, useEffect, useCallback } from 'react';
import { RefreshCw, AlertCircle, ChevronDown, ChevronRight, ArrowUp, ArrowDown, Pencil, EyeOff, Eye, Plus } from 'lucide-react';
import {
  errorMessage, canWrite, getCategories, addCategory, updateCategory, reorderCategories,
} from './api';
import { useConfirm, useNotify } from './ui';
import { card, field } from './appControlShared';

const ICONS = [
  'restaurant', 'home', 'bus', 'shopping_bag', 'movie', 'favorite', 'school', 'flight',
  'account_balance', 'work', 'trending_up', 'card_giftcard', 'replay', 'category',
];
const TABS = [{ type: 'outflow', label: 'Spending' }, { type: 'inflow', label: 'Income' }];

const iconBtn = 'p-2 rounded-lg text-slate-400 hover:bg-slate-500/20 hover:text-slate-200 disabled:opacity-30 disabled:hover:bg-transparent flex-shrink-0';

// Name boxes (and an icon list for a main). `initial` is the category being edited, or empty for a new one.
const CategoryForm = ({ initial, isMain, submitLabel, busy, onSubmit, onCancel }) => {
  const [name, setName] = useState(initial?.name ?? '');
  const [nameMy, setNameMy] = useState(initial?.name_my ?? '');
  const [icon, setIcon] = useState(initial?.icon ?? 'category');

  const submit = (e) => {
    e.preventDefault();
    const body = { name: name.trim(), name_my: nameMy.trim() };
    if (isMain) body.icon = icon;
    onSubmit(body);
  };

  return (
    <form onSubmit={submit} className="flex flex-col md:flex-row md:items-end gap-3 p-4 bg-slate-900/30">
      <label className="flex-1 min-w-0 text-xs text-slate-400 font-semibold">
        English name
        <input value={name} onChange={(e) => setName(e.target.value)} maxLength={60} className={`${field} mt-1`} />
      </label>
      <label className="flex-1 min-w-0 text-xs text-slate-400 font-semibold">
        Myanmar name (optional)
        <input value={nameMy} onChange={(e) => setNameMy(e.target.value)} maxLength={60} className={`${field} mt-1`} />
      </label>
      {isMain && (
        <label className="md:w-48 text-xs text-slate-400 font-semibold">
          Icon
          <select value={icon} onChange={(e) => setIcon(e.target.value)} className={`${field} mt-1`}>
            {ICONS.map((k) => <option key={k} value={k}>{k}</option>)}
          </select>
        </label>
      )}
      <div className="flex gap-2 flex-shrink-0">
        <button type="submit" disabled={busy || !name.trim()}
          className="px-4 py-2.5 bg-blue-500/20 border border-blue-500/40 rounded-xl text-blue-200 text-sm font-semibold hover:bg-blue-500/30 disabled:opacity-50">
          {submitLabel}
        </button>
        <button type="button" onClick={onCancel} disabled={busy}
          className="px-4 py-2.5 bg-slate-500/20 border border-slate-500/30 rounded-xl text-slate-300 text-sm font-semibold hover:bg-slate-500/30 disabled:opacity-50">
          Cancel
        </button>
      </div>
    </form>
  );
};

// One main or sub row with its buttons.
const Row = ({ cat, isMain, writable, busy, first, last, expanded, onToggle, onMove, onEdit, onHide }) => (
  <div className={`flex items-center gap-2 px-3 py-2.5 ${cat.hidden ? 'opacity-50' : ''}`}>
    {isMain ? (
      <button type="button" onClick={onToggle} aria-expanded={expanded}
        aria-label={`${expanded ? 'Collapse' : 'Expand'} ${cat.name}`} className={iconBtn}>
        {expanded ? <ChevronDown size={16} /> : <ChevronRight size={16} />}
      </button>
    ) : <span className="w-8 flex-shrink-0" />}
    <div className="flex-1 min-w-0">
      <div className={`truncate ${isMain ? 'font-semibold text-slate-100' : 'text-sm text-slate-200'}`}>
        {cat.name}
        {cat.name_my && <span className="text-slate-400 font-normal"> · {cat.name_my}</span>}
        {cat.hidden && <span className="ml-2 text-xs font-semibold text-slate-400 bg-slate-500/20 rounded px-1.5 py-0.5">hidden</span>}
      </div>
      {isMain && (
        <div className="text-xs text-slate-500">{cat.icon} · {cat.subs.length} sub{cat.subs.length === 1 ? '' : 's'}</div>
      )}
    </div>
    {writable && (
      <div className="flex items-center flex-shrink-0">
        <button type="button" onClick={() => onMove(-1)} disabled={busy || first} title="Move up" aria-label={`Move ${cat.name} up`} className={iconBtn}>
          <ArrowUp size={16} />
        </button>
        <button type="button" onClick={() => onMove(1)} disabled={busy || last} title="Move down" aria-label={`Move ${cat.name} down`} className={iconBtn}>
          <ArrowDown size={16} />
        </button>
        <button type="button" onClick={onEdit} disabled={busy} title="Edit" aria-label={`Edit ${cat.name}`} className={iconBtn}>
          <Pencil size={16} />
        </button>
        {!cat.protected && (
          <button type="button" onClick={onHide} disabled={busy}
            title={cat.hidden ? 'Unhide' : 'Hide'} aria-label={`${cat.hidden ? 'Unhide' : 'Hide'} ${cat.name}`} className={iconBtn}>
            {cat.hidden ? <Eye size={16} /> : <EyeOff size={16} />}
          </button>
        )}
      </div>
    )}
  </div>
);

const Categories = ({ token, adminRole }) => {
  const writable = canWrite(adminRole);
  const askConfirm = useConfirm();
  const notify = useNotify();
  const [lists, setLists] = useState(null);
  const [loadError, setLoadError] = useState(null);
  const [tab, setTab] = useState('outflow');
  const [open, setOpen] = useState({});          // main id -> expanded
  const [editing, setEditing] = useState(null);  // id being edited, or 'add:<parent id | main>'
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      setLists(await getCategories(token));
      setLoadError(null);
    } catch (err) {
      setLoadError(errorMessage(err, 'Failed to load categories'));
    }
  }, [token]);

  useEffect(() => { load(); }, [load]);

  // Runs a write; on success shows the notice and reloads the list. Returns whether it worked.
  const run = async (fn, okText, failText) => {
    setBusy(true);
    try {
      await fn();
      notify('success', okText);
      await load();
      return true;
    } catch (err) {
      notify('error', errorMessage(err, failText));
      return false;
    } finally {
      setBusy(false);
    }
  };

  const save = async (id, body) => {
    if (await run(() => updateCategory(token, id, { ...body, name_my: body.name_my || null }), 'Saved.', 'Could not save.')) setEditing(null);
  };

  const add = async (parent, body) => {
    const payload = { type: tab, parent_id: parent?.id ?? null, name: body.name };
    if (body.name_my) payload.name_my = body.name_my;
    if (!parent) payload.icon = body.icon;
    if (await run(() => addCategory(token, payload), 'Added.', 'Could not add.')) {
      setEditing(null);
      if (parent) setOpen((o) => ({ ...o, [parent.id]: true }));
    }
  };

  const move = (siblings, parent, index, delta) => {
    const ids = siblings.map((c) => c.id);
    const [moved] = ids.splice(index, 1);
    ids.splice(index + delta, 0, moved);
    return run(() => reorderCategories(token, { type: tab, parent_id: parent?.id ?? null, ids }), 'Order saved.', 'Could not reorder.');
  };

  const toggleHidden = async (cat) => {
    const hide = !cat.hidden;
    const ok = await askConfirm({
      title: `${hide ? 'Hide' : 'Unhide'} ${cat.name}?`,
      message: hide
        ? 'It leaves the app\'s category list and Ko Toe Pwar\'s list, and can\'t be chosen for new entries or budgets. Existing entries keep it.'
        : 'It comes back in the app\'s category list and Ko Toe Pwar\'s list.',
      confirmLabel: hide ? 'Hide' : 'Unhide',
      tone: hide ? 'danger' : 'primary',
      errorText: hide ? 'Could not hide the category.' : 'Could not unhide the category.',
      run: () => updateCategory(token, cat.id, { hidden: hide }),
    });
    if (ok) { notify('success', hide ? 'Hidden.' : 'Shown again.'); load(); }
  };

  if (!lists && !loadError) {
    return <div className="flex items-center justify-center p-20"><RefreshCw size={32} className="animate-spin text-blue-500" /></div>;
  }

  const mains = lists ? lists[tab] : [];

  return (
    <div className="animate-slideIn">
      <div className="mb-8 mt-2 md:mt-0 flex items-start justify-between gap-4">
        <div className="min-w-0">
          <h1 className="text-3xl md:text-4xl font-bold mb-2 bg-gradient-to-br from-slate-100 to-slate-400 bg-clip-text text-transparent">
            Categories
          </h1>
          <p className="text-slate-400 font-medium text-sm md:text-base">
            The spending and income categories people choose from{writable ? '' : ' (read-only)'}. Hiding one keeps old entries as they are.
          </p>
        </div>
        <button onClick={load} title="Reload" aria-label="Reload"
          className="p-3 bg-slate-500/20 border border-slate-400/20 rounded-xl text-slate-400 hover:bg-slate-500/30 flex-shrink-0">
          <RefreshCw size={18} />
        </button>
      </div>

      {loadError && (
        <div className="p-6 bg-red-500/5 border border-red-500/20 rounded-2xl flex flex-col md:flex-row items-start md:items-center gap-4 mb-6">
          <AlertCircle size={22} className="text-red-400 flex-shrink-0" />
          <div className="flex-1 text-sm text-red-300">{loadError}</div>
          <button onClick={load} className="px-4 py-2 bg-red-500/15 border border-red-500/30 rounded-lg text-red-300 text-sm font-semibold hover:bg-red-500/25 flex items-center gap-2">
            <RefreshCw size={14} /> Retry
          </button>
        </div>
      )}

      <div className="flex gap-2 mb-6">
        {TABS.map((t) => (
          <button key={t.type} type="button" aria-pressed={tab === t.type}
            onClick={() => { setTab(t.type); setEditing(null); }}
            className={`px-4 py-2.5 rounded-xl text-sm font-semibold border ${tab === t.type
              ? 'bg-blue-500/20 border-blue-500/40 text-blue-200'
              : 'bg-slate-500/20 border-slate-500/30 text-slate-300 hover:bg-slate-500/30'}`}>
            {t.label}
          </button>
        ))}
      </div>

      {lists && (
        <div className={`${card} overflow-hidden`}>
          {mains.map((main, mi) => (
            <div key={main.id} className="border-t border-white/5 first:border-t-0">
              {editing === main.id ? (
                <CategoryForm initial={main} isMain submitLabel="Save" busy={busy}
                  onSubmit={(body) => save(main.id, body)} onCancel={() => setEditing(null)} />
              ) : (
                <Row cat={main} isMain writable={writable} busy={busy} first={mi === 0} last={mi === mains.length - 1}
                  expanded={!!open[main.id]} onToggle={() => setOpen((o) => ({ ...o, [main.id]: !o[main.id] }))}
                  onMove={(d) => move(mains, null, mi, d)} onEdit={() => setEditing(main.id)} onHide={() => toggleHidden(main)} />
              )}
              {open[main.id] && (
                <div className="ml-4 md:ml-8 border-l border-white/5">
                  {main.subs.map((sub, si) => (
                    <div key={sub.id} className="border-t border-white/5">
                      {editing === sub.id ? (
                        <CategoryForm initial={sub} submitLabel="Save" busy={busy}
                          onSubmit={(body) => save(sub.id, body)} onCancel={() => setEditing(null)} />
                      ) : (
                        <Row cat={sub} writable={writable} busy={busy} first={si === 0} last={si === main.subs.length - 1}
                          onMove={(d) => move(main.subs, main, si, d)} onEdit={() => setEditing(sub.id)} onHide={() => toggleHidden(sub)} />
                      )}
                    </div>
                  ))}
                  {main.subs.length === 0 && <div className="px-4 py-3 text-sm text-slate-500">No subcategories.</div>}
                  {writable && (editing === `add:${main.id}` ? (
                    <CategoryForm submitLabel="Add" busy={busy}
                      onSubmit={(body) => add(main, body)} onCancel={() => setEditing(null)} />
                  ) : (
                    <button type="button" onClick={() => setEditing(`add:${main.id}`)} disabled={busy}
                      className="flex items-center gap-2 px-4 py-2.5 text-sm font-semibold text-blue-300 hover:text-blue-200 disabled:opacity-50">
                      <Plus size={14} /> Add sub
                    </button>
                  ))}
                </div>
              )}
            </div>
          ))}
          {mains.length === 0 && <div className="p-6 text-center text-sm text-slate-400">No categories.</div>}
          {writable && (
            <div className="border-t border-white/5">
              {editing === 'add:main' ? (
                <CategoryForm isMain submitLabel="Add" busy={busy}
                  onSubmit={(body) => add(null, body)} onCancel={() => setEditing(null)} />
              ) : (
                <button type="button" onClick={() => setEditing('add:main')} disabled={busy}
                  className="flex items-center gap-2 px-4 py-3 text-sm font-semibold text-blue-300 hover:text-blue-200 disabled:opacity-50">
                  <Plus size={14} /> Add main category
                </button>
              )}
            </div>
          )}
        </div>
      )}
    </div>
  );
};

export default Categories;

import { useState, useEffect, useCallback } from 'react';
import { RefreshCw, ChevronDown, ChevronRight, ArrowUp, ArrowDown, Pencil, EyeOff, Eye, Plus } from 'lucide-react';
import {
  errorMessage, canWrite, getCategories, addCategory, updateCategory, reorderCategories,
} from './api';
import { useConfirm, useNotify } from './ui';
import { Badge, Button, Card, ErrorState, IconButton, PageHeader, Segmented, Skeleton, inputClass } from './kit';

const ICONS = [
  'restaurant', 'home', 'bus', 'shopping_bag', 'movie', 'favorite', 'school', 'flight',
  'account_balance', 'work', 'trending_up', 'card_giftcard', 'replay', 'category',
];
const TABS = [{ type: 'outflow', label: 'Spending' }, { type: 'inflow', label: 'Income' }];

const iconBtn = 'h-8 w-8 inline-flex items-center justify-center rounded-full text-muted hover:bg-hover hover:text-ink disabled:opacity-30 disabled:hover:bg-transparent flex-shrink-0 focus-visible:outline focus-visible:outline-2 focus-visible:outline-jade';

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
    <form onSubmit={submit} className="flex flex-col md:flex-row md:items-end gap-3 p-4 bg-page">
      <label className="flex-1 min-w-0 text-xs text-body font-bold">
        English name
        <input value={name} onChange={(e) => setName(e.target.value)} maxLength={60} className={`${inputClass} mt-1.5`} />
      </label>
      <label className="flex-1 min-w-0 text-xs text-body font-bold">
        Myanmar name (optional)
        <input value={nameMy} onChange={(e) => setNameMy(e.target.value)} maxLength={60} className={`${inputClass} mt-1.5`} />
      </label>
      {isMain && (
        <label className="md:w-48 text-xs text-body font-bold">
          Icon
          <select value={icon} onChange={(e) => setIcon(e.target.value)} className={`${inputClass} mt-1.5`}>
            {ICONS.map((k) => <option key={k} value={k}>{k}</option>)}
          </select>
        </label>
      )}
      <div className="flex gap-2 flex-shrink-0">
        <Button type="submit" variant="primary" disabled={busy || !name.trim()}>{submitLabel}</Button>
        <Button onClick={onCancel} disabled={busy}>Cancel</Button>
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
      <div className={`truncate ${isMain ? 'font-bold text-ink' : 'text-sm text-body'}`}>
        {cat.name}
        {cat.name_my && <span lang="my" className="text-muted font-normal"> · {cat.name_my}</span>}
        {cat.hidden && <Badge className="ml-2 align-middle">hidden</Badge>}
      </div>
      {isMain && (
        <div className="text-xs text-muted">{cat.icon} · {cat.subs.length} sub{cat.subs.length === 1 ? '' : 's'}</div>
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
    return (
      <div aria-busy="true" aria-label="Loading categories" className="flex flex-col gap-4">
        <Skeleton className="h-8 w-40" />
        <Skeleton className="h-64 w-full" />
      </div>
    );
  }

  const mains = lists ? lists[tab] : [];

  return (
    <div className="animate-slideIn flex flex-col gap-6">
      <PageHeader
        group="App"
        title="Categories"
        description={`The spending and income categories people choose from${writable ? '' : ' (read-only)'}. Hiding one keeps old entries as they are.`}
        actions={<IconButton label="Reload" icon={RefreshCw} onClick={load} />}
      />

      {loadError && <ErrorState title={loadError} onRetry={load} />}

      <Segmented label="Category type" value={tab} options={TABS.map((t) => ({ value: t.type, label: t.label }))}
        onChange={(type) => { setTab(type); setEditing(null); }} className="self-start" />

      {lists && (
        <Card padded={false}>
          {mains.map((main, mi) => (
            <div key={main.id} className="border-t border-line-soft first:border-t-0">
              {editing === main.id ? (
                <CategoryForm initial={main} isMain submitLabel="Save" busy={busy}
                  onSubmit={(body) => save(main.id, body)} onCancel={() => setEditing(null)} />
              ) : (
                <Row cat={main} isMain writable={writable} busy={busy} first={mi === 0} last={mi === mains.length - 1}
                  expanded={!!open[main.id]} onToggle={() => setOpen((o) => ({ ...o, [main.id]: !o[main.id] }))}
                  onMove={(d) => move(mains, null, mi, d)} onEdit={() => setEditing(main.id)} onHide={() => toggleHidden(main)} />
              )}
              {open[main.id] && (
                <div className="ml-4 md:ml-8 border-l border-line-soft">
                  {main.subs.map((sub, si) => (
                    <div key={sub.id} className="border-t border-line-soft">
                      {editing === sub.id ? (
                        <CategoryForm initial={sub} submitLabel="Save" busy={busy}
                          onSubmit={(body) => save(sub.id, body)} onCancel={() => setEditing(null)} />
                      ) : (
                        <Row cat={sub} writable={writable} busy={busy} first={si === 0} last={si === main.subs.length - 1}
                          onMove={(d) => move(main.subs, main, si, d)} onEdit={() => setEditing(sub.id)} onHide={() => toggleHidden(sub)} />
                      )}
                    </div>
                  ))}
                  {main.subs.length === 0 && <div className="px-4 py-3 text-sm text-muted">No subcategories.</div>}
                  {writable && (editing === `add:${main.id}` ? (
                    <CategoryForm submitLabel="Add" busy={busy}
                      onSubmit={(body) => add(main, body)} onCancel={() => setEditing(null)} />
                  ) : (
                    <div className="px-3 py-2">
                      <Button variant="ghost" size="sm" icon={Plus} onClick={() => setEditing(`add:${main.id}`)} disabled={busy}>
                        Add sub
                      </Button>
                    </div>
                  ))}
                </div>
              )}
            </div>
          ))}
          {mains.length === 0 && <div className="p-6 text-center text-sm text-muted">No categories.</div>}
          {writable && (
            <div className="border-t border-line-soft">
              {editing === 'add:main' ? (
                <CategoryForm isMain submitLabel="Add" busy={busy}
                  onSubmit={(body) => add(null, body)} onCancel={() => setEditing(null)} />
              ) : (
                <div className="px-3 py-2.5">
                  <Button variant="ghost" size="sm" icon={Plus} onClick={() => setEditing('add:main')} disabled={busy}>
                    Add main category
                  </Button>
                </div>
              )}
            </div>
          )}
        </Card>
      )}
    </div>
  );
};

export default Categories;

import { useState, useEffect, useCallback, useRef } from 'react';
import {
  ArrowUp, ArrowDown, Pencil, Plus, Search, Tag, Utensils, House, Bus, ShoppingBag, Film, Heart, GraduationCap,
  Plane, Landmark, Briefcase, TrendingUp, Gift, RotateCcw,
} from 'lucide-react';
import {
  errorMessage, canWrite, getCategories, addCategory, updateCategory, reorderCategories,
} from './api';
import { useConfirm, useNotify } from './ui';
import { Badge, Button, Card, ErrorState, IconButton, PageHeader, ReloadButton, Segmented, Skeleton, TextField, cx, inputClass } from './kit';
import { draftChanged, filterMains, iconChoices, subCountLabel } from './categoriesShared';

const ICON_COMPONENT = {
  restaurant: Utensils, home: House, bus: Bus, shopping_bag: ShoppingBag, movie: Film, favorite: Heart,
  school: GraduationCap, flight: Plane, account_balance: Landmark, work: Briefcase, trending_up: TrendingUp,
  card_giftcard: Gift, replay: RotateCcw, category: Tag,
};
const GlyphFor = ({ name, size = 18 }) => {
  const Glyph = ICON_COMPONENT[name] || Tag;
  return <Glyph size={size} aria-hidden="true" className="flex-shrink-0" />;
};

const TABS = [{ type: 'outflow', label: 'Spending' }, { type: 'inflow', label: 'Income' }];
const TYPE_LABEL = { outflow: 'Spending', inflow: 'Income' };

const arrowBtn = 'h-6 w-6 inline-flex items-center justify-center rounded-full text-muted hover:bg-hover hover:text-ink disabled:opacity-30 disabled:hover:bg-transparent flex-shrink-0 focus-visible:outline focus-visible:outline-2 focus-visible:outline-jade';

// One sub as a small chip. A button for someone who can edit; plain text for a moderator.
const SubChip = ({ sub, selected, writable, onPick }) => {
  const body = (
    <>
      {sub.name}
      {sub.name_my && <span lang="my" className="font-normal text-muted">{sub.name_my}</span>}
      {sub.hidden && <span className="text-[11px] font-bold text-muted">hidden</span>}
    </>
  );
  const look = cx(
    'inline-flex items-center gap-1.5 h-7 px-2.5 rounded-lg text-[13px] font-semibold text-ink border',
    sub.hidden ? 'border-dashed border-outline bg-transparent text-muted' : 'border-line bg-page',
    selected && '!border-jade ring-1 ring-jade',
  );
  if (!writable) return <span className={look}>{body}</span>;
  return (
    <button type="button" onClick={onPick} aria-pressed={selected} aria-label={`Edit ${sub.name}`}
      className={cx(look, 'cursor-pointer hover:bg-hover focus-visible:outline focus-visible:outline-2 focus-visible:outline-jade')}>
      {body}
    </button>
  );
};

// One main category as a card with all its subs as chips.
const MainCard = ({ main, writable, busy, first, last, selectedId, onPick, onAddSub, onMove }) => {
  const selected = selectedId === main.id;
  return (
    <div className={cx(
      'flex gap-3 p-3.5 rounded-[14px] border box-border',
      selected ? 'bg-jade-container border-[1.5px] border-jade' : 'bg-card border-line',
      main.hidden && !selected && 'opacity-70',
    )}>
      {writable && (
        <div className="flex flex-col items-center justify-center flex-shrink-0">
          <button type="button" onClick={() => onMove(-1)} disabled={busy || first} aria-label={`Move ${main.name} up`} title="Move up" className={arrowBtn}>
            <ArrowUp size={14} aria-hidden="true" />
          </button>
          <button type="button" onClick={() => onMove(1)} disabled={busy || last} aria-label={`Move ${main.name} down`} title="Move down" className={arrowBtn}>
            <ArrowDown size={14} aria-hidden="true" />
          </button>
        </div>
      )}
      <span className={cx(
        'w-[38px] h-[38px] flex-shrink-0 rounded-xl inline-flex items-center justify-center border',
        selected ? 'bg-jade-fill border-jade-fill text-on-jade' : 'bg-page border-line text-jade',
      )}>
        <GlyphFor name={main.icon} />
      </span>
      <div className="flex-1 min-w-0 flex flex-col gap-2">
        <div className="flex flex-wrap items-baseline gap-x-2 gap-y-0.5">
          <span className="text-[15px] font-bold text-ink break-words">{main.name}</span>
          {main.name_my && <span lang="my" className="text-[13px] text-muted">{main.name_my}</span>}
          <span className="text-xs text-muted">· {subCountLabel(main.subs.length)} · {main.icon}</span>
          {main.hidden && <Badge>hidden</Badge>}
        </div>
        <div className="flex flex-wrap gap-1.5">
          {main.subs.map((sub) => (
            <SubChip key={sub.id} sub={sub} writable={writable} selected={selectedId === sub.id} onPick={() => onPick(sub.id)} />
          ))}
          {writable && (
            <button type="button" onClick={onAddSub} disabled={busy}
              className="inline-flex items-center gap-1 h-7 px-2.5 rounded-lg border-0 bg-transparent text-jade text-[13px] font-bold cursor-pointer hover:bg-jade-container disabled:opacity-60 focus-visible:outline focus-visible:outline-2 focus-visible:outline-jade">
              <Plus size={14} aria-hidden="true" />Add sub<span className="sr-only"> to {main.name}</span>
            </button>
          )}
        </div>
      </div>
      {writable && (
        <IconButton label={`Edit ${main.name}`} icon={Pencil} size="sm" onClick={() => onPick(main.id)} aria-pressed={selected} />
      )}
    </div>
  );
};

// The right-hand panel: edit a category, or add one. It keeps its own typed text, so a search, a reload or a save
// never wipes it; the boxes are read-only while a save runs, so nothing typed in that moment is lost.
const EditPanel = ({ mode, cat, parent, typeLabel, busy, canUp, canDown, onDirty, onSubmit, onCancel, onMove, onToggleHidden }) => {
  const isMain = !parent;
  const [name, setName] = useState(cat?.name ?? '');
  const [nameMy, setNameMy] = useState(cat?.name_my ?? '');
  const [icon, setIcon] = useState(cat?.icon ?? 'category');

  const changed = draftChanged({ name, nameMy, icon }, mode === 'edit' ? cat : null, isMain);
  useEffect(() => { onDirty(changed); }, [changed, onDirty]);
  useEffect(() => () => onDirty(false), [onDirty]);

  const submit = (e) => {
    e.preventDefault();
    const body = { name: name.trim(), name_my: nameMy.trim() };
    if (isMain) body.icon = icon;
    onSubmit(body);
  };

  const title = mode === 'add' ? (isMain ? 'New category' : 'New subcategory') : (isMain ? 'Edit category' : 'Edit subcategory');
  const subtitle = mode === 'add'
    ? (isMain ? typeLabel : `${parent.name} · ${typeLabel}`)
    : `${isMain ? cat.name : `${parent.name} · ${cat.name}`} · ${typeLabel}`;

  return (
    <Card title={title} subtitle={subtitle}>
      <form onSubmit={submit} className="flex flex-col gap-4">
        <TextField label="English name" value={name} onChange={(e) => setName(e.target.value)} maxLength={60} readOnly={busy} />
        <TextField label="Myanmar name (optional)" value={nameMy} onChange={(e) => setNameMy(e.target.value)} maxLength={60} readOnly={busy} lang="my" />
        {isMain && (
          <div role="group" aria-label="Icon" className="flex flex-col gap-1.5">
            <span className="text-xs font-bold text-body">Icon</span>
            <div className="grid grid-cols-7 gap-1.5">
              {iconChoices(cat?.icon).map((key) => (
                <button key={key} type="button" aria-label={`Icon ${key}`} title={key} aria-pressed={icon === key}
                  onClick={() => { if (!busy) setIcon(key); }}
                  className={cx(
                    'h-10 rounded-[10px] inline-flex items-center justify-center cursor-pointer border focus-visible:outline focus-visible:outline-2 focus-visible:outline-jade',
                    icon === key ? 'bg-jade-fill border-jade-fill text-on-jade' : 'bg-card border-line text-body hover:bg-hover',
                  )}>
                  <GlyphFor name={key} />
                </button>
              ))}
            </div>
          </div>
        )}
        {mode === 'edit' && (
          cat.protected ? (
            <p className="m-0 text-[13px] leading-normal text-muted">This category can&apos;t be hidden.</p>
          ) : (
            <div className="flex items-center gap-3 min-w-0">
              <button type="button" role="switch" aria-checked={!cat.hidden} aria-label="Shown in the app"
                onClick={onToggleHidden} disabled={busy}
                className={cx(
                  'flex-shrink-0 w-10 h-6 p-0 border-0 rounded-xl flex items-center cursor-pointer disabled:opacity-60 disabled:cursor-not-allowed focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-jade',
                  cat.hidden ? 'bg-outline' : 'bg-jade-fill',
                )}>
                <span className={cx('w-5 h-5 rounded-full bg-white shadow-[0_1px_2px_rgba(0,0,0,0.25)] transition-[margin]', cat.hidden ? 'ml-0.5' : 'ml-[18px]')} />
              </button>
              <div className="flex flex-col min-w-0">
                <span className="text-sm font-bold text-ink">Shown in the app</span>
                <span className="text-[13px] leading-normal text-muted">Hidden ones stay on old entries. Changing this asks first and applies at once.</span>
              </div>
            </div>
          )
        )}
        {mode === 'edit' && !isMain && (
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-xs font-bold text-body mr-1">Order</span>
            <Button size="sm" icon={ArrowUp} onClick={() => onMove(-1)} disabled={busy || !canUp}>Move earlier</Button>
            <Button size="sm" icon={ArrowDown} onClick={() => onMove(1)} disabled={busy || !canDown}>Move later</Button>
          </div>
        )}
        <div className="flex flex-wrap items-center justify-end gap-2">
          <Button variant="ghost" onClick={onCancel} disabled={busy}>Cancel</Button>
          <Button type="submit" variant="primary" disabled={busy || !name.trim()}>{mode === 'add' ? 'Add' : 'Save'}</Button>
        </div>
      </form>
    </Card>
  );
};

const Categories = ({ token, adminRole }) => {
  const writable = canWrite(adminRole);
  const askConfirm = useConfirm();
  const notify = useNotify();
  const [lists, setLists] = useState(null);
  const [loadError, setLoadError] = useState(null);
  const [tab, setTab] = useState('outflow');
  const [query, setQuery] = useState('');
  const [sel, setSel] = useState(null);   // { mode: 'edit', id } | { mode: 'add', parentId: id | null } | null
  const [busy, setBusy] = useState(false);
  const dirtyRef = useRef(false);
  const panelRef = useRef(null);
  const setDirty = useCallback((v) => { dirtyRef.current = v; }, []);

  const load = useCallback(async () => {
    try {
      setLists(await getCategories(token));
      setLoadError(null);
    } catch (err) {
      setLoadError(errorMessage(err, 'Failed to load categories'));
    }
  }, [token]);

  useEffect(() => { load(); }, [load]);

  // Before the panel is pointed at something else: a typed-but-unsaved edit asks first.
  const okToLeave = async () => {
    if (!dirtyRef.current) return true;
    const ok = await askConfirm({
      title: 'Discard your changes?',
      message: 'You have unsaved changes in the edit panel.',
      confirmLabel: 'Discard',
      tone: 'danger',
    });
    if (ok) dirtyRef.current = false;
    return ok;
  };

  const open = async (next) => {
    if (sel && sel.mode === next.mode && sel.id === next.id && sel.parentId === next.parentId) return;
    if (!(await okToLeave())) return;
    setSel(next);
    if (typeof window !== 'undefined' && window.innerWidth < 900) {
      setTimeout(() => panelRef.current?.scrollIntoView?.({ block: 'nearest', behavior: 'smooth' }), 0);
    }
  };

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

  const mains = lists ? lists[tab] : [];
  const findCat = (id) => {
    for (const m of mains) {
      if (m.id === id) return { cat: m, parent: null, siblings: mains };
      const s = m.subs.find((x) => x.id === id);
      if (s) return { cat: s, parent: m, siblings: m.subs };
    }
    return null;
  };

  const save = async (id, body) => {
    await run(() => updateCategory(token, id, { ...body, name_my: body.name_my || null }), 'Saved.', 'Could not save.');
  };

  const add = async (parent, body) => {
    const payload = { type: tab, parent_id: parent?.id ?? null, name: body.name };
    if (body.name_my) payload.name_my = body.name_my;
    if (!parent) payload.icon = body.icon;
    if (await run(() => addCategory(token, payload), 'Added.', 'Could not add.')) {
      dirtyRef.current = false;
      setSel(null);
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

  const switchTab = async (type) => {
    if (type === tab) return;
    if (!(await okToLeave())) return;
    setTab(type);
    setSel(null);
  };

  if (!lists && !loadError) {
    return (
      <div aria-busy="true" aria-label="Loading categories" className="flex flex-col gap-4">
        <Skeleton className="h-8 w-40" />
        <Skeleton className="h-64 w-full" />
      </div>
    );
  }

  const shown = filterMains(mains, query);
  const counts = lists ? { outflow: lists.outflow.length, inflow: lists.inflow.length } : {};
  const editing = sel?.mode === 'edit' ? findCat(sel.id) : null;
  const addParent = sel?.mode === 'add' && sel.parentId != null ? mains.find((m) => m.id === sel.parentId) : null;
  const selectedId = sel?.mode === 'edit' ? sel.id : null;

  let panel = null;
  if (writable) {
    if (editing) {
      const idx = editing.siblings.findIndex((c) => c.id === editing.cat.id);
      panel = (
        <EditPanel key={`edit-${editing.cat.id}`} mode="edit" cat={editing.cat} parent={editing.parent} typeLabel={TYPE_LABEL[tab]}
          busy={busy} canUp={idx > 0} canDown={idx < editing.siblings.length - 1} onDirty={setDirty}
          onSubmit={(body) => save(editing.cat.id, body)} onCancel={async () => { if (await okToLeave()) setSel(null); }}
          onMove={(d) => move(editing.siblings, editing.parent, idx, d)} onToggleHidden={() => toggleHidden(editing.cat)} />
      );
    } else if (sel?.mode === 'add' && (sel.parentId == null || addParent)) {
      panel = (
        <EditPanel key={`add-${sel.parentId ?? 'main'}`} mode="add" cat={null} parent={addParent} typeLabel={TYPE_LABEL[tab]}
          busy={busy} onDirty={setDirty} onSubmit={(body) => add(addParent, body)}
          onCancel={async () => { if (await okToLeave()) setSel(null); }} />
      );
    } else {
      panel = (
        <Card title="Edit category" subtitle="Pick a category on the left to edit it, or add a new one." />
      );
    }
  }

  return (
    <div className="animate-slideIn flex flex-col gap-6">
      <PageHeader
        group="App"
        title="Categories"
        description="The spending and income categories people pick from. Use the arrows to reorder; a hidden category stays on entries that already use it."
        actions={<ReloadButton onClick={load} />}
      />

      {loadError && <ErrorState title={loadError} onRetry={load} />}

      {lists && (
        <div className="flex flex-wrap gap-4 items-start">
          <div className="flex-[2_1_520px] min-w-0 flex flex-col gap-4">
            <div className="flex flex-wrap items-center gap-2.5 min-w-0">
              <Segmented label="Category type" value={tab} className="self-start"
                options={TABS.map((t) => ({ value: t.type, label: t.label, count: counts[t.type] }))}
                onChange={switchTab} />
              <span className="flex-1" />
              <div className="relative flex-[1_1_220px] min-w-[200px]">
                <Search size={17} aria-hidden="true" className="absolute left-3 top-[11px] text-muted pointer-events-none" />
                <input type="search" aria-label="Find a category" placeholder="Find a category" value={query}
                  onChange={(e) => setQuery(e.target.value)} className={`${inputClass} !rounded-full !pl-[38px]`} />
              </div>
            </div>

            {shown.map((main) => {
              const mi = mains.findIndex((m) => m.id === main.id);
              return (
                <MainCard key={main.id} main={main} writable={writable} busy={busy} first={mi === 0} last={mi === mains.length - 1}
                  selectedId={selectedId}
                  onPick={(id) => open({ mode: 'edit', id })}
                  onAddSub={() => open({ mode: 'add', parentId: main.id })}
                  onMove={(d) => move(mains, null, mi, d)} />
              );
            })}
            {shown.length === 0 && (
              <div className="p-6 text-center text-sm text-muted">
                {mains.length === 0 ? 'No categories.' : `No category matches “${query.trim()}”.`}
              </div>
            )}
            {writable && (
              <Button icon={Plus} onClick={() => open({ mode: 'add', parentId: null })} disabled={busy} className="self-start">
                Add main category
              </Button>
            )}
          </div>
          {writable && <div ref={panelRef} className="flex-[1_1_300px] min-w-0 flex flex-col gap-4">{panel}</div>}
        </div>
      )}
    </div>
  );
};

export default Categories;

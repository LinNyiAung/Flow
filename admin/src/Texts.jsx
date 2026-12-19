import { useState, useEffect, useCallback, useMemo } from 'react';
import { Search } from 'lucide-react';
import { apiRequest, errorMessage, canWrite } from './api';
import { Button, Card, ErrorState, PageHeader, ReloadButton, Segmented, Skeleton, cx, inputClass } from './kit';
import TextRow from './TextRow';
import {
  matches, isChanged, groupByArea, areaSubtitle, saveLabel, pickArea,
} from './textsShared';

const Texts = ({ token, adminRole }) => {
  const writable = canWrite(adminRole);
  const [texts, setTexts] = useState([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState(null);
  const [query, setQuery] = useState('');
  const [onlyChanged, setOnlyChanged] = useState(false);
  const [picked, setPicked] = useState(null);       // the area on show (when no search is active)
  const [dirty, setDirty] = useState({});           // editor id -> area, for every edit not yet saved
  const [savingArea, setSavingArea] = useState(null);
  const [areaResult, setAreaResult] = useState(null); // { area, saved, failed } after the last area save

  // The language editors list themselves here (see TextRow). `savers` holds their latest save/reset; `onDirty`
  // keeps the per-area count of unsaved edits.
  const onDirty = useCallback((id, area, flag, key) => {
    setDirty((prev) => {
      if ((id in prev) === flag) return prev;
      const next = { ...prev };
      if (flag) next[id] = { area, key }; else delete next[id];
      return next;
    });
  }, []);
  const registry = useMemo(() => ({ savers: new Map(), onDirty }), [onDirty]);

  const fetchTexts = useCallback(async () => {
    try {
      const data = await apiRequest('/api/admin/texts', { token });
      setTexts(data.texts);
      setLoadError(null);
    } catch (err) {
      setLoadError(errorMessage(err, 'Failed to load texts'));
    } finally {
      setLoading(false);
    }
  }, [token]);

  useEffect(() => {
    fetchTexts();
  }, [fetchTexts]);

  const reloadAll = () => {
    setLoading(true);
    fetchTexts();
  };

  // Refetch after a conflict. The rows stay mounted, so the person's typing is kept (their editors follow the new
  // server text but keep a dirty draft). Resolves to null on success or an error message; nothing changes on failure.
  const reloadOne = async () => {
    try {
      const data = await apiRequest('/api/admin/texts', { token });
      setTexts(data.texts);
      setLoadError(null);
      return null;
    } catch (err) {
      return errorMessage(err, 'Failed to reload this text');
    }
  };

  const onChanged = (key, lang, override) => {
    setTexts((list) => list.map((t) => (t.key === key
      ? { ...t, override: { ...t.override, [lang]: override } }
      : t)));
  };

  // One "Save N changes" per area: each edited box is saved on its own, one after the other (each keeps its own
  // version check, so a conflict shows on that box and the others still save).
  // The area's boxes are read-only while it saves, so nothing typed meanwhile can be overwritten. When it is done a
  // line says how many saved, and focus moves to the first box that failed.
  const saveArea = async (areaName) => {
    setSavingArea(areaName);
    setAreaResult(null);
    // Only the rows that are shown: a row hidden by the search or the Changed filter is never saved behind the scenes.
    const todo = [...registry.savers.entries()].filter(([, e]) => e.area === areaName && e.dirty && visibleKeys.has(e.key));
    let saved = 0;
    let firstFailed = null;
    for (const [id, entry] of todo) {
      if (await entry.save()) saved += 1;
      else if (!firstFailed) firstFailed = id;
    }
    setSavingArea(null);
    setAreaResult({ area: areaName, saved, failed: todo.length - saved });
    if (firstFailed) setTimeout(() => document.getElementById(firstFailed)?.focus(), 0);
  };

  const q = query.trim().toLowerCase();
  const visible = useMemo(
    () => texts.filter((t) => matches(t, q) && (!onlyChanged || isChanged(t))),
    [texts, q, onlyChanged],
  );
  const areas = useMemo(() => groupByArea(visible), [visible]);
  const changedCount = useMemo(() => texts.filter(isChanged).length, [texts]);
  // With a search the matches from every area show together; otherwise one area at a time. Every row stays mounted
  // (the ones that are not shown are hidden), so an edit that is not saved yet is kept when the person searches,
  // filters or looks at another area.
  const allAreas = useMemo(() => groupByArea(texts), [texts]);
  const visibleKeys = useMemo(() => new Set(visible.map((t) => t.key)), [visible]);
  const current = q ? null : pickArea(areas, picked)?.name;
  const dirtyIn = (name) => Object.values(dirty).filter((d) => d.area === name).length;
  // What the area's Save button counts: only the unsaved edits in rows that are shown.
  const dirtyShown = (name) => Object.values(dirty).filter((d) => d.area === name && visibleKeys.has(d.key)).length;

  // "Saved N" goes after about 4 seconds, or as soon as the area is edited again. A failure line stays until the next save.
  useEffect(() => {
    if (!areaResult || areaResult.failed) return undefined;
    const t = setTimeout(() => setAreaResult(null), 4000);
    return () => clearTimeout(t);
  }, [areaResult]);
  const resultArea = areaResult && !areaResult.failed ? areaResult.area : null;
  const resultEdited = resultArea !== null && dirtyShown(resultArea) > 0 && savingArea === null;
  useEffect(() => {
    if (resultEdited) setAreaResult(null);
  }, [resultEdited]);

  const pickAreaByName = (name) => {
    setPicked(name);
    setQuery('');
  };

  if (loading && texts.length === 0) {
    return (
      <div aria-busy="true" aria-label="Loading texts" className="flex flex-col gap-4">
        <Skeleton className="h-8 w-40" />
        <Skeleton className="h-64 w-full" />
      </div>
    );
  }

  return (
    <div className="animate-slideIn flex flex-col gap-6">
      <PageHeader
        group="App"
        title="Texts"
        description="Change the words the app shows, in English and Myanmar, without a new release. Reset brings back the default."
        actions={<ReloadButton onClick={reloadAll} loading={loading} />}
      />

      {loadError && <ErrorState title={loadError} onRetry={reloadAll} />}

      <div className="flex flex-col md:flex-row md:items-start gap-4">
        <aside className="w-full md:w-[220px] flex-shrink-0">
          <Card className="!p-3.5 !gap-3.5">
            <div className="relative">
              <Search size={16} aria-hidden="true" className="absolute left-3.5 top-1/2 -translate-y-1/2 text-muted" />
              <input type="search" aria-label="Search all texts" placeholder="Search all texts"
                value={query} onChange={(e) => setQuery(e.target.value)} className={`${inputClass} !rounded-full pl-10`} />
            </div>
            <Segmented
              label="Show"
              value={onlyChanged ? 'changed' : 'all'}
              onChange={(v) => setOnlyChanged(v === 'changed')}
              options={[{ value: 'all', label: 'All' }, { value: 'changed', label: 'Changed', count: changedCount }]}
            />
            <div>
              <div className="text-[11px] font-extrabold uppercase tracking-[0.06em] text-muted mb-1.5 px-1">Areas</div>
              <nav aria-label="Areas" className="flex flex-wrap md:flex-col gap-1">
                {areas.map((a) => (
                  <button
                    key={a.name}
                    type="button"
                    aria-current={a.name === current ? 'page' : undefined}
                    onClick={() => pickAreaByName(a.name)}
                    className={cx(
                      'flex items-center justify-between gap-2 min-h-9 px-2.5 py-1.5 rounded-lg border-0 text-left text-[13px] cursor-pointer transition-colors md:w-full',
                      'focus-visible:outline focus-visible:outline-2 focus-visible:outline-jade',
                      a.name === current ? 'bg-jade-container text-jade font-bold' : 'bg-transparent text-body font-semibold hover:bg-hover',
                    )}
                  >
                    <span className="min-w-0 break-words">{a.name}</span>
                    <span className="flex items-center gap-1.5 flex-shrink-0">
                      {dirtyIn(a.name) > 0 && <span role="img" aria-label="Unsaved changes" className="w-1.5 h-1.5 rounded-full bg-gold" />}
                      <span className="tabular-nums opacity-70">{a.items.length}</span>
                    </span>
                  </button>
                ))}
              </nav>
            </div>
          </Card>
        </aside>

        <div className="flex-1 min-w-0 flex flex-col gap-4">
          {areas.length === 0 && !loadError && (
            <div className="text-sm text-muted p-6 text-center">
              {onlyChanged && !q ? 'No texts have been changed yet.' : 'No texts match.'}
            </div>
          )}

          {allAreas.map((area) => {
            const n = dirtyShown(area.name);
            const shownItems = area.items.filter((t) => visibleKeys.has(t.key));
            const on = shownItems.length > 0 && (q || area.name === current);
            const result = areaResult?.area === area.name ? areaResult : null;
            return (
              <Card
                key={area.name}
                className={on ? undefined : 'hidden'}
                title={area.name}
                subtitle={areaSubtitle(shownItems)}
                actions={writable && (
                  <>
                    {result && (
                      <span role="status" className={cx('text-[13px] font-semibold', result.failed ? 'text-red' : 'text-jade')}>
                        {result.failed ? `Saved ${result.saved}, ${result.failed} couldn't be saved` : `Saved ${result.saved}`}
                      </span>
                    )}
                    <Button variant="primary" size="sm" disabled={n === 0} busy={savingArea === area.name} onClick={() => saveArea(area.name)}>
                      {saveLabel(n)}
                    </Button>
                  </>
                )}
              >
                <div className="-mt-1.5">
                  {area.items.map((item) => (
                    <TextRow key={item.key} item={item} writable={writable} token={token}
                      locked={savingArea === area.name} hidden={!visibleKeys.has(item.key)}
                      registry={registry} onChanged={onChanged} onReload={reloadOne} />
                  ))}
                </div>
              </Card>
            );
          })}
        </div>
      </div>
    </div>
  );
};

export default Texts;

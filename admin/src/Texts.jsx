import { useState, useEffect, useCallback, useMemo } from 'react';
import { RefreshCw, Search } from 'lucide-react';
import { apiRequest, errorMessage, canWrite } from './api';
import { Button, Card, ErrorState, IconButton, PageHeader, Skeleton, inputClass } from './kit';
import TextRow from './TextRow';

const matches = (item, q) => {
  if (!q) return true;
  const hay = [
    item.key, item.default.en, item.default.my,
    item.override?.en?.text, item.override?.my?.text,
  ].filter(Boolean).join('\n').toLowerCase();
  return hay.includes(q);
};

const isChanged = (item) => !!(item.override?.en || item.override?.my);

const Texts = ({ token, adminRole }) => {
  const writable = canWrite(adminRole);
  const [texts, setTexts] = useState([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState(null);
  const [query, setQuery] = useState('');
  const [onlyChanged, setOnlyChanged] = useState(false);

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

  const q = query.trim().toLowerCase();
  const visible = useMemo(
    () => texts.filter((t) => matches(t, q) && (!onlyChanged || isChanged(t))),
    [texts, q, onlyChanged],
  );
  const areas = useMemo(() => {
    const out = [];
    for (const t of visible) {
      let g = out.find((a) => a.name === t.area);
      if (!g) { g = { name: t.area, items: [] }; out.push(g); }
      g.items.push(t);
    }
    return out;
  }, [visible]);
  const changedCount = useMemo(() => texts.filter(isChanged).length, [texts]);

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
        description={<>Edit the words the app and its emails show{writable ? '' : ' (read-only)'}. Keep every {'{placeholder}'} exactly as listed.</>}
        actions={<IconButton label="Reload" icon={RefreshCw} onClick={reloadAll} className={loading ? '[&>svg]:animate-spin' : ''} />}
      />

      {loadError && <ErrorState title={loadError} onRetry={reloadAll} />}

      <div className="flex flex-col md:flex-row md:items-center gap-3">
        <div className="relative flex-1 min-w-0">
          <Search size={16} aria-hidden="true" className="absolute left-3.5 top-1/2 -translate-y-1/2 text-muted" />
          <input type="search" aria-label="Search texts" placeholder="Search by key or text, in either language"
            value={query} onChange={(e) => setQuery(e.target.value)} className={`${inputClass} !rounded-full pl-10`} />
        </div>
        <Button variant={onlyChanged ? 'primary' : 'secondary'} aria-pressed={onlyChanged}
          onClick={() => setOnlyChanged((v) => !v)} className="flex-shrink-0">
          Changed ({changedCount})
        </Button>
      </div>

      {areas.length === 0 && !loadError && (
        <div className="text-sm text-muted p-6 text-center">
          {onlyChanged && !q ? 'No texts have been changed yet.' : 'No texts match.'}
        </div>
      )}

      {areas.map((area) => (
        <Card key={area.name} padded={false}
          title={<>{area.name} <span className="text-muted font-semibold">({area.items.length})</span></>}>
          <div>
            {area.items.map((item) => (
              <TextRow key={item.key} item={item} writable={writable}
                token={token} onChanged={onChanged} onReload={reloadOne} />
            ))}
          </div>
        </Card>
      ))}
    </div>
  );
};

export default Texts;

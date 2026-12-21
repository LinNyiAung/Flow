import { useState, useEffect, useRef, useCallback } from 'react';
import {
  getPlanChanges, undoPlanChange, getAppControlChanges, undoAppControlChange, errorMessage,
} from './api';
import { useConfirm, useNotify } from './ui';
import { fmtWhen } from './yangonTime';
import { fmtCount } from './numbers';
import { Badge, Button, Card, ErrorState, Skeleton } from './kit';
import {
  changeLines, whoText, undoneText, historyNote, undoErrorText, mergePage,
} from './changesShared';

const PAGE = 50;
const MAX_PAGE = 100;   // the server's largest page: a reload keeps what is on screen up to this

const AREAS = {
  plans: {
    subtitle: 'Scheduled and past changes to Plans. Undo puts the old values back as a new change.',
    list: getPlanChanges,
    undo: undoPlanChange,
    changed: 'Plans',
  },
  app_control: {
    subtitle: 'Who changed what here. Undo puts the old setting back.',
    list: getAppControlChanges,
    undo: undoAppControlChange,
    changed: 'App control',
  },
};

const KIND_BADGE = {
  undo: { text: 'Undo', tone: 'grey' },
  schedule_start: { text: 'Schedule started', tone: 'blue' },
  schedule_end: { text: 'Schedule ended', tone: 'blue' },
};

/** A save refused because the page is out of date: the server's message (who changed it and when) and a Reload button. Nothing is merged or retried. */
export const StaleNotice = ({ text, onReload }) => (text ? (
  <div role="alert" className="flex flex-wrap items-center gap-3 px-4 py-3 bg-gold-container text-gold rounded-xl text-[13px] font-medium">
    <span className="min-w-0 flex-1 basis-[240px] break-words">{text}</span>
    <Button size="sm" onClick={onReload}>Reload</Button>
  </div>
) : null);

/**
 * The Changes card at the bottom of Plans and App control: every save with who made it and when (Yangon time), one line
 * per field, and Undo for whoever may write. `reloadKey` reloads the list (a save on the page); `onUndone` tells the page
 * to reload its values and its base after an undo. `nameOf(switchKey)` gives App control's switch names. `children`
 * show above the card (Plans puts its schedules there).
 */
const SettingsChanges = ({ token, area, writable, locked = false, reloadKey = 0, onUndone, nameOf, children }) => {
  const config = AREAS[area];
  const askConfirm = useConfirm();
  const notify = useNotify();
  const [items, setItems] = useState([]);
  const [total, setTotal] = useState(0);
  const [historyStart, setHistoryStart] = useState(null);
  const [loaded, setLoaded] = useState(false);
  const [error, setError] = useState(null);
  const [attempt, setAttempt] = useState(0);
  const [more, setMore] = useState(false);
  const shown = useRef(0);   // rows on screen, so a reload keeps them
  shown.current = items.length;

  const ctx = { switchName: nameOf };

  useEffect(() => {
    const controller = new AbortController();
    const limit = Math.min(MAX_PAGE, Math.max(PAGE, shown.current));
    config.list(token, 0, limit, controller.signal)
      .then((res) => {
        setItems(res.items);
        setTotal(res.total);
        setHistoryStart(res.history_start ?? null);
        setError(null);
        setLoaded(true);
      })
      .catch((err) => {
        if (err?.name === 'AbortError') return;
        setError(errorMessage(err, 'Could not load the changes.'));
        setLoaded(true);
      });
    return () => controller.abort();
  }, [token, config, reloadKey, attempt]);

  const reloadList = useCallback(() => setAttempt((n) => n + 1), []);

  const loadMore = async () => {
    setMore(true);
    try {
      const res = await config.list(token, items.length, PAGE);
      setItems((list) => mergePage(list, res.items));
      setTotal(res.total);
    } catch (err) {
      notify('error', errorMessage(err, 'Could not load more changes.'));
    } finally {
      setMore(false);
    }
  };

  const undo = async (change) => {
    const lines = changeLines(change, ctx);
    const done = await askConfirm({
      title: 'Undo this change?',
      message: (
        <>
          <div>This puts the old {change.area === 'plans' ? 'values' : 'setting'} back as a new change.</div>
          {change.kind === 'schedule_end' && <div className="mt-1.5">The scheduled values come back and stay until you change them.</div>}
          <ul className="list-none m-0 mt-3 p-0 flex flex-col gap-1.5">
            {lines.map((l) => <li key={l} className="break-words text-[13px] text-ink">{l}</li>)}
          </ul>
        </>
      ),
      confirmLabel: 'Undo',
      cancelLabel: 'Keep it',
      tone: 'warning',
      errorText: 'Could not undo the change.',
      run: async () => {
        try {
          await config.undo(token, change.id);
        } catch (err) {
          // Whatever the reason, the list is out of date or the change can't go back: show the truth, say why.
          reloadList();
          throw new Error(undoErrorText(err, ctx));
        }
      },
    });
    if (done) {
      notify('success', 'Undone.');
      reloadList();
      if (onUndone) onUndone(change);
    }
  };

  return (
    <div className="flex flex-col gap-6">
      {children}
      <Card
        title="Changes"
        subtitle={config.subtitle}
        padded
      >
        {error && <ErrorState title="Couldn't load this" text={error} onRetry={() => { setLoaded(false); reloadList(); }} />}
        {!loaded && (
          <div aria-busy="true" className="flex flex-col gap-3">
            <Skeleton className="h-4 w-1/3" />
            <Skeleton className="h-3 w-2/3" />
            <Skeleton className="h-3 w-1/2" />
          </div>
        )}
        {loaded && !error && items.length === 0 && (
          <p className="m-0 text-sm text-muted">No changes yet. New saves on this page will be listed here.</p>
        )}
        {items.length > 0 && (
          <ul className="list-none m-0 p-0" aria-label={`Changes to ${config.changed}`}>
            {items.map((c) => {
              const badge = KIND_BADGE[c.kind];
              const lines = changeLines(c, ctx);
              return (
                <li key={c.id} className="grid grid-cols-1 md:grid-cols-[150px_150px_minmax(0,1fr)_auto] gap-x-4 gap-y-1.5 py-3 border-t border-line-soft first:border-t-0 first:pt-0 items-start">
                  <span className="text-[13px] text-muted whitespace-nowrap">{fmtWhen(c.created_at)}</span>
                  <span className="text-[13px] font-semibold text-body break-all min-w-0">{whoText(c)}</span>
                  <div className="min-w-0 flex flex-col gap-1">
                    {badge && <span><Badge tone={badge.tone}>{badge.text}</Badge></span>}
                    {lines.length === 0
                      ? <span className="text-sm text-muted break-words">{c.summary}</span>
                      : lines.map((l) => <span key={l} className="text-sm text-ink break-words">{l}</span>)}
                    {c.undone_by && <span className="text-xs text-muted">{undoneText(c.undone_by)}</span>}
                  </div>
                  <div className="md:justify-self-end">
                    {writable && c.can_undo && !c.undone_by && (
                      <Button size="sm" onClick={() => undo(c)} disabled={locked} title={locked ? 'Save or discard your edits first' : undefined}>Undo</Button>
                    )}
                  </div>
                </li>
              );
            })}
          </ul>
        )}
        {items.length > 0 && items.length < total && (
          <div className="flex justify-center">
            <Button onClick={loadMore} busy={more}>Load more ({fmtCount(total - items.length)} left)</Button>
          </div>
        )}
        {locked && writable && items.some((c) => c.can_undo && !c.undone_by) && (
          <p className="m-0 text-xs leading-normal text-muted">Save or discard your edits first, then you can undo a change.</p>
        )}
        {loaded && !error && <p className="m-0 text-xs leading-normal text-muted">{historyNote(historyStart)}</p>}
      </Card>
    </div>
  );
};

export default SettingsChanges;

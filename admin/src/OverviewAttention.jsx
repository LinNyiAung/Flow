import { useEffect, useState } from 'react';
import { ArrowUpCircle, Bell, BellRing, Bot, CalendarClock, ChevronRight, MessageSquare, Send } from 'lucide-react';
import { errorMessage, getAttention } from './api';
import { attentionTiles } from './overviewHelpers';
import { fmtCount } from './numbers';
import { ErrorState, cx } from './kit';
import AttentionSkeleton, { ATTENTION_GRID } from './AttentionSkeleton';

const ICONS = { requests: ArrowUpCircle, feedback: MessageSquare, ai: Bot, broadcasts: Send, jobs: CalendarClock, alerts: BellRing };
const TONES = {
  jade: 'bg-jade-container text-jade',
  gold: 'bg-gold-container text-gold',
  blue: 'bg-blue-container text-blue',
  red: 'bg-red-container text-red',
};

/** One tile: a button that opens the page where the owner can act. */
const Tile = ({ tile, onOpen }) => {
  const Icon = ICONS[tile.id] || Bell;
  return (
    <button
      type="button"
      onClick={() => onOpen(tile.tab)}
      className="flex items-center gap-3 md:flex-col md:items-stretch md:gap-2.5 p-3.5 md:p-4 rounded-[14px] md:rounded-2xl bg-card border border-line text-left cursor-pointer min-w-0 shadow-card hover:bg-hover focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-jade"
    >
      <span className="flex items-center justify-between md:w-full flex-shrink-0">
        <span className={cx('w-9 h-9 md:w-[34px] md:h-[34px] rounded-[10px] inline-flex items-center justify-center', TONES[tile.tone] || TONES.jade)}>
          <Icon size={18} aria-hidden="true" />
        </span>
        <ChevronRight size={18} aria-hidden="true" className="hidden md:block text-muted" />
      </span>
      <span className="flex-1 min-w-0 flex flex-col gap-0.5">
        <span className="flex items-baseline gap-2 min-w-0">
          <span className="text-[26px] leading-tight font-extrabold text-ink tabular-nums">{fmtCount(tile.count)}</span>
          <span className="text-[15px] md:text-sm font-bold text-ink break-words min-w-0">{tile.label}</span>
        </span>
        <span className="text-[13px] text-muted break-words">{tile.sub}</span>
      </span>
      <ChevronRight size={18} aria-hidden="true" className="md:hidden flex-shrink-0 text-muted" />
    </button>
  );
};

/**
 * The Overview's "Needs attention" row, from `GET /api/admin/attention`. It loads on its own and again whenever
 * `reloadKey` changes (the page's Reload). A failed load shows only the error with Retry, never tiles of zeros.
 * The jobs and alerts tiles are for a super admin only (the server sends null to everyone else).
 */
const OverviewAttention = ({ token, role, reloadKey = 0, onNavigate }) => {
  const [retry, setRetry] = useState(0);
  const [state, setState] = useState({ key: null, data: null, error: null });
  const key = `${reloadKey}|${retry}`;

  useEffect(() => {
    const controller = new AbortController();
    getAttention(token, controller.signal)
      .then((data) => setState({ key, data, error: null }))
      .catch((err) => {
        if (err?.name === 'AbortError') return;
        console.error(err);
        setState({ key, data: null, error: errorMessage(err, 'Could not load what needs attention') });
      });
    return () => controller.abort();
  }, [token, key]);

  const settled = state.key === key; // an older answer never shows for a newer reload
  const tiles = settled && state.data ? attentionTiles(state.data, role) : [];

  return (
    <div className="flex flex-col gap-2.5">
      <h2 className="m-0 text-sm font-extrabold text-ink">Needs attention</h2>
      {!settled ? (
        <AttentionSkeleton />
      ) : state.error ? (
        <ErrorState title="Couldn't load what needs attention." text={state.error} onRetry={() => setRetry((n) => n + 1)} />
      ) : (
        <div className={ATTENTION_GRID}>
          {tiles.map((t) => <Tile key={t.id} tile={t} onOpen={onNavigate} />)}
        </div>
      )}
    </div>
  );
};

export default OverviewAttention;

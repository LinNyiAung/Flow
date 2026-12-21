import { pctText } from './growthShared';

/**
 * One row per step: its label, the count and "· 78%", a jade bar of the share (with a track behind it) and a line of
 * small print under it. `rows` is [{ id, label, count, share, sub }] (see `funnelRows` in growthShared.js);
 * `ariaLabel` names the group for screen readers.
 */
const FunnelBars = ({ rows, ariaLabel }) => (
  <ul aria-label={ariaLabel} className="list-none m-0 p-0 flex flex-col gap-4">
    {rows.map((row) => {
      const pct = row.share === null || row.share === undefined ? 0 : Math.max(0, Math.min(1, row.share)) * 100;
      const shareText = pctText(row.share);
      return (
        <li key={row.id} className="flex flex-col gap-1.5 min-w-0">
          <div className="flex justify-between gap-2 text-sm">
            <span className="font-semibold text-ink min-w-0 break-words">{row.label}</span>
            <span className="text-body flex-shrink-0">
              <b className="text-ink tabular-nums">{Number(row.count).toLocaleString('en-US')}</b> {'\u00b7'} {shareText}
            </span>
          </div>
          <div role="img" aria-label={`${row.label}: ${Number(row.count).toLocaleString('en-US')}, ${shareText}`} className="h-3.5 rounded bg-track">
            <div className="h-full rounded bg-jade" style={{ width: `${pct}%` }} />
          </div>
          {row.sub && <span className="text-xs text-muted break-words">{row.sub}</span>}
        </li>
      );
    })}
  </ul>
);

export default FunnelBars;

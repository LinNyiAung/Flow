import { Skeleton } from './kit';

/** The grid the Needs attention tiles sit in (also used by the real tiles). */
export const ATTENTION_GRID = 'grid grid-cols-1 gap-2.5 md:grid-cols-[repeat(auto-fill,minmax(210px,1fr))] md:gap-4';

/** Four grey tiles: the look of the Needs attention row while it loads (and while its code is fetched). */
const AttentionSkeleton = () => (
  <div className={ATTENTION_GRID} aria-busy="true" aria-label="Loading what needs attention">
    {Array.from({ length: 4 }, (_, i) => (
      <div key={i} className="flex items-center gap-3 md:flex-col md:items-stretch md:gap-2.5 p-3.5 md:p-4 rounded-[14px] md:rounded-2xl bg-card border border-line shadow-card">
        <Skeleton className="w-9 h-9 !rounded-[10px] flex-shrink-0" />
        <div className="flex-1 min-w-0 flex flex-col gap-1.5">
          <Skeleton className="h-5 w-2/3" />
          <Skeleton className="h-3 w-3/4" />
        </div>
      </div>
    ))}
  </div>
);

export default AttentionSkeleton;

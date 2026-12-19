import { useState, useEffect, useCallback } from 'react';
import { RefreshCw } from 'lucide-react';
import { errorMessage, getUserUsage, resetUserUsage } from './api';
import { planLabel, featureLabel } from './planLabels';
import { ConfirmDialog } from './ui';
import { Badge, Button, Card, ErrorState, Skeleton, cx } from './kit';
import { fmtCount, fmtUsd } from './numbers';
import { nextMonthFirst, utcMonthName } from './usersHelpers';

const fmtNum = fmtCount;

const Bar = ({ pct, label, warn }) => (
  <div role="img" aria-label={label} className="h-1.5 rounded-[3px] bg-track overflow-hidden">
    <div className={cx('h-full rounded-[3px]', warn ? 'bg-gold' : 'bg-chart-1')} style={{ width: `${Math.max(0, Math.min(100, pct))}%` }} />
  </div>
);

// ─── AI usage ─────────────────────────────────────────────────────────────────
// (Moved out of UserDetail.jsx unchanged so the page's main bundle stays under 500 kB; the page loads it when opened.)
const UsageCard = ({ token, user, writable }) => {
  const [usage, setUsage] = useState(null);
  const [error, setError] = useState(null);
  const [loading, setLoading] = useState(true);
  const [confirming, setConfirming] = useState(false);
  const [resetting, setResetting] = useState(false);
  const [resetError, setResetError] = useState(null);

  const load = useCallback(async () => {
    try {
      setUsage(await getUserUsage(token, user.id));
      setError(null);
    } catch (err) {
      setError(errorMessage(err, 'Failed to load usage'));
    } finally {
      setLoading(false);
    }
  }, [token, user.id]);

  useEffect(() => { load(); }, [load]);

  const doReset = async () => {
    setResetting(true);
    setResetError(null);
    try {
      await resetUserUsage(token, user.id);
      setConfirming(false);
      await load();
    } catch (err) {
      setConfirming(false);
      setResetError(errorMessage(err, 'Failed to reset usage'));
    } finally {
      setResetting(false);
    }
  };

  const cap = Number(usage?.cost_cap_usd) || 0;
  const spend = Number(usage?.month_spend_usd) || 0;

  return (
    <Card
      title="AI usage this month"
      subtitle={usage ? `${utcMonthName()}, counted in UTC. Limits come from the ${planLabel(usage.plan)} plan.${usage.plan !== user.subscription_type ? ` (${planLabel(user.subscription_type)} has ended.)` : ''}` : `${utcMonthName()}, counted in UTC.`}
      actions={writable && usage && (
        <Button size="sm" icon={RefreshCw} onClick={() => setConfirming(true)} disabled={resetting}>Reset usage</Button>
      )}
    >
      {loading && !usage && (
        <div aria-busy="true" aria-label="Loading usage" className="flex flex-col gap-3">
          <Skeleton className="h-12 w-full" />
          <Skeleton className="h-3 w-2/3" />
          <Skeleton className="h-3 w-1/2" />
        </div>
      )}

      {error && <ErrorState title={error} onRetry={() => { setLoading(true); load(); }} />}

      {usage && (
        <>
          <div className="flex flex-wrap items-center gap-x-3 gap-y-2 px-4 py-3.5 rounded-xl bg-jade-container text-jade-deep">
            <span className="text-sm font-semibold">AI spend</span>
            <span className="text-[22px] font-extrabold tabular-nums">{fmtUsd(usage.month_spend_usd)}</span>
            <span className="text-[13px]">of the {fmtUsd(usage.cost_cap_usd)} monthly cap</span>
            {usage.cost_cap_reached && <Badge tone="red">Cost cap reached</Badge>}
            <div className="flex-1 basis-[160px] h-1.5 rounded-[3px] bg-jade/20">
              <div className="h-full rounded-[3px] bg-jade" style={{ width: `${cap > 0 ? Math.min(100, (spend / cap) * 100) : 0}%` }} />
            </div>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-x-[18px] gap-y-4">
            {Object.entries(usage.features).map(([feature, u]) => {
              const counted = u.mode === 'counted';
              const atLimit = counted && u.used >= u.limit;
              return (
                <div key={feature} className="flex flex-col gap-1.5 min-w-0">
                  <div className="flex justify-between gap-2 text-sm">
                    <span className="font-semibold text-ink truncate">{featureLabel(feature)}</span>
                    {counted ? (
                      <span className="text-body tabular-nums whitespace-nowrap" title={`Per ${u.period}`}><b className={atLimit ? 'text-gold' : 'text-ink'}>{fmtNum(u.used)}</b> of {fmtNum(u.limit)}</span>
                    ) : (
                      <span className={cx('whitespace-nowrap', u.mode === 'locked' ? 'text-muted' : 'text-body')}>{u.mode === 'included' ? 'Included' : 'Locked'}</span>
                    )}
                  </div>
                  {counted && <Bar pct={u.limit > 0 ? (u.used / u.limit) * 100 : 100} warn={atLimit} label={`${featureLabel(feature)}: ${fmtNum(u.used)} of ${fmtNum(u.limit)}`} />}
                  {atLimit && u.period === 'month' && <div className="text-xs text-gold">Limit reached, resets {nextMonthFirst()}</div>}
                </div>
              );
            })}
          </div>
        </>
      )}

      {resetError && <div role="alert" className="text-xs text-red break-words">{resetError}</div>}

      {confirming && (
        <ConfirmDialog
          title="Reset usage?"
          message={`${user.name || user.email} gets a fresh allowance: this week's and this month's counts go back to 0 and the cost cap restarts. The usage history for cost reports is kept.`}
          confirmLabel="Reset usage"
          tone="warning"
          busy={resetting}
          onConfirm={doReset}
          onCancel={() => setConfirming(false)}
        />
      )}
    </Card>
  );
};

export default UsageCard;

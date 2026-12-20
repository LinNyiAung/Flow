import { useEffect, useState } from 'react';
import { CalendarClock, ChevronRight, PartyPopper } from 'lucide-react';
import { errorMessage, getEnding, getLapsed } from './api';
import { actionErrorMessage } from './refusals';
import { PLAN_TONE, planLabel } from './planLabels';
import { fmtRelativeDay } from './yangonTime';
import { endingSubtitle, lapsedSubtitle, leftText, paidBeforeText, statusBadge } from './renewalsShared';
import { Badge, Button, Card, DataTable, EmptyState, ErrorState, Segmented, Skeleton } from './kit';

const PAGE_SIZE = 50;
const PREVIEW_SIZE = 5;
const DAY_OPTIONS = [
  { value: 7, label: '7 days' },
  { value: 14, label: '14 days' },
  { value: 30, label: '30 days' },
];

const failText = (err, fallback) => actionErrorMessage(err, errorMessage(err, fallback));

const PlanBadge = ({ plan }) => <Badge tone={PLAN_TONE[plan] ?? 'blue'}>{planLabel(plan)}</Badge>;

/** A person's name over their email (masked by the server for moderators). */
const PersonCell = ({ item }) => (
  <div className="flex flex-col gap-px min-w-0">
    <span className="font-bold text-ink break-words">{item.name || 'Unnamed'}</span>
    {item.email && <span className="text-xs text-muted break-all">{item.email}</span>}
  </div>
);

const OpenButton = ({ item, onOpenUser }) => (
  <Button size="sm" icon={ChevronRight} aria-label={`Open ${item.name || 'this person'}`} onClick={() => onOpenUser(item.user_id)}>Open</Button>
);

const RowsSkeleton = ({ label }) => (
  <div aria-busy="true" aria-label={label} className="flex flex-col gap-3">
    <Skeleton className="h-4 w-1/3" />
    <Skeleton className="h-4 w-2/3" />
    <Skeleton className="h-4 w-1/2" />
  </div>
);

/** The foot of a card: a problem with the last "more" click, then the button. */
const MoreFoot = ({ error, children }) => (
  <div className="flex flex-col items-center gap-2">
    {error && <div role="alert" className="text-[13px] text-red break-words">{error}</div>}
    {children}
  </div>
);

/**
 * "Ending in the next <n> days": the 7 / 14 / 30 switch, the paid plans that end in that window with the person, plan,
 * end day, days left and status, and "Open" to the person's page. `days` and `onDays` belong to the page (the download
 * uses them). Kyat shows only when the server sent a number (super admins).
 */
export const EndingCard = ({ token, days, onDays, reloadKey, onOpenUser, onRetry }) => {
  const [state, setState] = useState({ key: null, items: null, total: 0, monthly: null, error: null });
  const [loadingMore, setLoadingMore] = useState(false);
  const [moreError, setMoreError] = useState('');
  const key = `${days}|${reloadKey}`;
  const loading = state.key !== key;

  useEffect(() => {
    const ctl = new AbortController();
    getEnding(token, days, 0, PAGE_SIZE, ctl.signal)
      .then((r) => {
        setMoreError('');
        setState({ key, items: Array.isArray(r?.items) ? r.items : [], total: Number(r?.total) || 0, monthly: r?.monthly_mmk ?? null, error: null });
      })
      .catch((err) => {
        if (ctl.signal.aborted) return;
        console.error(err);
        setState({ key, items: null, total: 0, monthly: null, error: failText(err, 'Failed to load the plans that are ending') });
      });
    return () => ctl.abort();
  }, [token, days, key]);

  const items = loading ? null : state.items;
  const error = loading ? null : state.error;

  const loadMore = async () => {
    if (loadingMore || !items) return;
    const keyAtStart = state.key;
    setLoadingMore(true);
    setMoreError('');
    try {
      const r = await getEnding(token, days, items.length, PAGE_SIZE);
      const more = Array.isArray(r?.items) ? r.items : [];
      // A page that answers after the window or the reload changed belongs to an older list: drop it.
      setState((s) => (s.key === keyAtStart ? { ...s, items: [...(s.items || []), ...more], total: Number(r?.total) || s.total } : s));
    } catch (err) {
      setMoreError(failText(err, 'Failed to load more'));
    } finally {
      setLoadingMore(false);
    }
  };

  return (
    <Card
      title={`Ending in the next ${days} days`}
      subtitle={items ? endingSubtitle(state.total, state.monthly) : undefined}
      actions={<Segmented label="Days" options={DAY_OPTIONS} value={days} onChange={onDays} />}
    >
      {error ? (
        <ErrorState title={error} onRetry={onRetry} />
      ) : !items ? (
        <RowsSkeleton label="Loading the plans that are ending" />
      ) : items.length === 0 ? (
        <EmptyState icon={CalendarClock} title={`No paid plans end in the next ${days} days.`} />
      ) : (
        <>
          <div className="hidden md:block -mx-5">
            <DataTable minWidth={720} aria-label={`Paid plans ending in the next ${days} days`}>
              <thead>
                <tr>
                  <th scope="col">Person</th>
                  <th scope="col">Plan</th>
                  <th scope="col">Ends</th>
                  <th scope="col">Left</th>
                  <th scope="col">Status</th>
                  <th scope="col" className="!text-right"><span className="sr-only">Open</span></th>
                </tr>
              </thead>
              <tbody>
                {items.map((item) => {
                  const badge = statusBadge(item.status);
                  return (
                    <tr key={item.user_id}>
                      <td className="max-w-[260px]"><PersonCell item={item} /></td>
                      <td><PlanBadge plan={item.plan} /></td>
                      <td className="whitespace-nowrap">{fmtRelativeDay(item.ends_at)}</td>
                      <td className="whitespace-nowrap">{leftText(item.days_left)}</td>
                      <td><Badge tone={badge.tone}>{badge.label}</Badge></td>
                      <td><div className="flex justify-end"><OpenButton item={item} onOpenUser={onOpenUser} /></div></td>
                    </tr>
                  );
                })}
              </tbody>
            </DataTable>
          </div>

          <ul className="md:hidden list-none m-0 p-0 flex flex-col gap-2.5">
            {items.map((item) => {
              const badge = statusBadge(item.status);
              return (
                <li key={item.user_id} className="flex flex-col gap-2.5 p-3.5 rounded-[14px] bg-card border border-line min-w-0">
                  <div className="flex items-start justify-between gap-2.5 min-w-0">
                    <PersonCell item={item} />
                    <PlanBadge plan={item.plan} />
                  </div>
                  <div className="text-[13px] text-body">
                    Ends {fmtRelativeDay(item.ends_at)} <span className="text-muted">{'\u00b7'} {leftText(item.days_left)} left</span>
                  </div>
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <Badge tone={badge.tone}>{badge.label}</Badge>
                    <OpenButton item={item} onOpenUser={onOpenUser} />
                  </div>
                </li>
              );
            })}
          </ul>

          {(items.length < state.total || moreError) && (
            <MoreFoot error={moreError}>
              <Button size="sm" busy={loadingMore} onClick={loadMore}>Load more</Button>
            </MoreFoot>
          )}
        </>
      )}
    </Card>
  );
};

/**
 * "Didn't renew": the people back on Free in the last 30 days, newest first. It shows the first few; "See all <n>"
 * loads the rest in pages of 50.
 */
export const LapsedCard = ({ token, reloadKey, onOpenUser, onRetry }) => {
  const [state, setState] = useState({ key: null, items: null, total: 0, error: null });
  const [expanded, setExpanded] = useState(false);
  const [loadingMore, setLoadingMore] = useState(false);
  const [moreError, setMoreError] = useState('');
  const key = String(reloadKey);
  const loading = state.key !== key;

  useEffect(() => {
    const ctl = new AbortController();
    getLapsed(token, 30, 0, PREVIEW_SIZE, ctl.signal)
      .then((r) => {
        setMoreError('');
        setExpanded(false);
        setState({ key, items: Array.isArray(r?.items) ? r.items : [], total: Number(r?.total) || 0, error: null });
      })
      .catch((err) => {
        if (ctl.signal.aborted) return;
        console.error(err);
        setState({ key, items: null, total: 0, error: failText(err, 'Failed to load the people who did not renew') });
      });
    return () => ctl.abort();
  }, [token, key]);

  const items = loading ? null : state.items;
  const error = loading ? null : state.error;

  const loadMore = async () => {
    if (loadingMore || !items) return;
    const keyAtStart = state.key;
    setLoadingMore(true);
    setMoreError('');
    try {
      const r = await getLapsed(token, 30, items.length, PAGE_SIZE);
      const more = Array.isArray(r?.items) ? r.items : [];
      setState((s) => (s.key === keyAtStart ? { ...s, items: [...(s.items || []), ...more], total: Number(r?.total) || s.total } : s));
      setExpanded(true);
    } catch (err) {
      setMoreError(failText(err, 'Failed to load more'));
    } finally {
      setLoadingMore(false);
    }
  };

  return (
    <Card title={'Didn\u2019t renew'} subtitle={items ? lapsedSubtitle(state.total) : undefined}>
      {error ? (
        <ErrorState title={error} onRetry={onRetry} />
      ) : !items ? (
        <RowsSkeleton label="Loading the people who did not renew" />
      ) : items.length === 0 ? (
        <EmptyState icon={PartyPopper} title="Nobody went back to Free in the last 30 days." />
      ) : (
        <>
          <div className="hidden md:block -mx-5">
            <DataTable minWidth={560} aria-label="People back on Free">
              <thead>
                <tr>
                  <th scope="col">Person</th>
                  <th scope="col">Was on</th>
                  <th scope="col">Ended</th>
                  <th scope="col">Paid before</th>
                  <th scope="col" className="!text-right"><span className="sr-only">Open</span></th>
                </tr>
              </thead>
              <tbody>
                {items.map((item) => (
                  <tr key={item.user_id}>
                    <td className="max-w-[220px]"><PersonCell item={item} /></td>
                    <td><PlanBadge plan={item.was_on} /></td>
                    <td className="whitespace-nowrap">{fmtRelativeDay(item.ended_at)}</td>
                    <td className="whitespace-nowrap">{paidBeforeText(item.paid_months)}</td>
                    <td><div className="flex justify-end"><OpenButton item={item} onOpenUser={onOpenUser} /></div></td>
                  </tr>
                ))}
              </tbody>
            </DataTable>
          </div>

          <ul className="md:hidden list-none m-0 p-0 flex flex-col gap-2.5">
            {items.map((item) => (
              <li key={item.user_id} className="flex flex-col gap-2.5 p-3.5 rounded-[14px] bg-card border border-line min-w-0">
                <div className="flex items-start justify-between gap-2.5 min-w-0">
                  <PersonCell item={item} />
                  <PlanBadge plan={item.was_on} />
                </div>
                <div className="text-[13px] text-body">
                  Ended {fmtRelativeDay(item.ended_at)} <span className="text-muted">{'\u00b7'} {paidBeforeText(item.paid_months)}</span>
                </div>
                <div><OpenButton item={item} onOpenUser={onOpenUser} /></div>
              </li>
            ))}
          </ul>

          {(items.length < state.total || moreError) && (
            <MoreFoot error={moreError}>
              <Button size="sm" variant="ghost" icon={ChevronRight} busy={loadingMore} onClick={loadMore}>
                {expanded ? 'Load more' : `See all ${state.total.toLocaleString('en-US')}`}
              </Button>
            </MoreFoot>
          )}
        </>
      )}
    </Card>
  );
};

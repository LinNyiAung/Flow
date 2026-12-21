import { useEffect, useRef, useState } from 'react';
import { CalendarClock, ChevronRight, PartyPopper } from 'lucide-react';
import { errorMessage, getEnding, getLapsed } from './api';
import { actionErrorMessage } from './refusals';
import { PLAN_TONE, planLabel } from './planLabels';
import { fmtRelativeDay } from './yangonTime';
import { RenewDialog } from './RenewDialog';
import { hasRenewOffer, renewButtonLabel } from './renewShared';
import { appendUnique, endingSubtitle, lapsedSubtitle, leftText, paidBeforeText, statusBadge } from './renewalsShared';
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

/** A person's name over their email (masked by the server for moderators); both stay on one line, the full text in `title`. */
const PersonCell = ({ item }) => (
  <div className="flex flex-col gap-px min-w-0">
    <span className="font-bold text-ink truncate" title={item.name || 'Unnamed'}>{item.name || 'Unnamed'}</span>
    {item.email && <span className="text-xs text-muted truncate" title={item.email}>{item.email}</span>}
  </div>
);

const OpenButton = ({ item, onOpenUser }) => (
  <Button size="sm" icon={ChevronRight} aria-label={`Open ${item.name || 'this person'}`} onClick={() => onOpenUser(item.user_id)}>Open</Button>
);

/** "Renew as before: ..." for a row that has an offer (the server gives none to moderators); nothing otherwise. */
const RenewButton = ({ item, onRenew }) => (
  hasRenewOffer(item) ? <Button size="sm" variant="primary" onClick={() => onRenew(item)}>{renewButtonLabel(item.renew_as_before)}</Button> : null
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

// The "load more" state belongs to one list (its key): a different window or a reload starts clean.
const NO_MORE = { key: null, busy: false, error: '' };

/**
 * "Ending in the next <n> days": the 7 / 14 / 30 switch, the paid plans that end in that window with the person, plan,
 * end day, days left and status, and "Open" to the person's page. `days` and `onDays` belong to the page (the download
 * uses them). Kyat shows only when the server sent a number (super admins). A table from 1024 px, cards below.
 */
export const EndingCard = ({ token, days, onDays, reloadKey, onOpenUser, onRetry }) => {
  const [state, setState] = useState({ key: null, items: null, total: 0, monthly: null, error: null });
  const [more, setMore] = useState(NO_MORE);
  const [renewing, setRenewing] = useState(null);   // the row whose Renew dialog is open
  const moreCtl = useRef(null);
  const key = `${days}|${reloadKey}`;
  const loading = state.key !== key;
  const loadingMore = more.key === key && more.busy;
  const moreError = more.key === key ? more.error : '';

  useEffect(() => {
    const ctl = new AbortController();
    getEnding(token, days, 0, PAGE_SIZE, ctl.signal)
      .then((r) => {
        setState({ key, items: Array.isArray(r?.items) ? r.items : [], total: Number(r?.total) || 0, monthly: r?.monthly_mmk ?? null, error: null });
      })
      .catch((err) => {
        if (ctl.signal.aborted) return;
        console.error(err);
        setState({ key, items: null, total: 0, monthly: null, error: failText(err, 'Failed to load the plans that are ending') });
      });
    return () => {
      ctl.abort();
      moreCtl.current?.abort(); // a "load more" still in flight belongs to the list that is going away
    };
  }, [token, days, key]);

  const items = loading ? null : state.items;
  const error = loading ? null : state.error;

  const loadMore = async () => {
    if (loadingMore || !items) return;
    const keyAtStart = state.key;
    const ctl = new AbortController();
    moreCtl.current = ctl;
    setMore({ key: keyAtStart, busy: true, error: '' });
    try {
      const r = await getEnding(token, days, items.length, PAGE_SIZE, ctl.signal);
      const page = Array.isArray(r?.items) ? r.items : [];
      setState((s) => (s.key === keyAtStart ? { ...s, items: appendUnique(s.items, page), total: Number(r?.total) || s.total } : s));
      setMore({ key: keyAtStart, busy: false, error: '' });
    } catch (err) {
      if (ctl.signal.aborted) {
        // The list went away (or the token rotated) mid-request: don't leave the button busy for the same key.
        setMore((m) => (m.key === keyAtStart ? NO_MORE : m));
        return;
      }
      setMore({ key: keyAtStart, busy: false, error: failText(err, 'Failed to load more') });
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
          <div className="hidden lg:block -mx-5">
            <DataTable aria-label={`Paid plans ending in the next ${days} days`}>
              <thead>
                <tr>
                  <th scope="col" className="!px-3">Person</th>
                  <th scope="col" className="!px-3">Plan</th>
                  <th scope="col" className="!px-3">Ends</th>
                  <th scope="col" className="!px-3">Left</th>
                  <th scope="col" className="!px-3">Status</th>
                  <th scope="col" className="!px-3 !text-right"><span className="sr-only">Open</span></th>
                </tr>
              </thead>
              <tbody>
                {items.map((item) => {
                  const badge = statusBadge(item.status);
                  return (
                    <tr key={item.user_id}>
                      <td className="!px-3"><div className="max-w-[190px]"><PersonCell item={item} /></div></td>
                      <td className="!px-3"><PlanBadge plan={item.plan} /></td>
                      <td className="!px-3 whitespace-nowrap">{fmtRelativeDay(item.ends_at)}</td>
                      <td className="!px-3 whitespace-nowrap">{leftText(item.days_left)}</td>
                      <td className="!px-3"><Badge tone={badge.tone}>{badge.label}</Badge></td>
                      <td className="!px-3"><div className="flex flex-wrap justify-end gap-2"><RenewButton item={item} onRenew={setRenewing} /><OpenButton item={item} onOpenUser={onOpenUser} /></div></td>
                    </tr>
                  );
                })}
              </tbody>
            </DataTable>
          </div>

          <ul className="lg:hidden list-none m-0 p-0 flex flex-col gap-2.5">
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
                    <div className="flex flex-wrap items-center justify-end gap-2">
                      <RenewButton item={item} onRenew={setRenewing} />
                      <OpenButton item={item} onOpenUser={onOpenUser} />
                    </div>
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
      {renewing && hasRenewOffer(renewing) && (
        <RenewDialog
          token={token} person={{ user_id: renewing.user_id, name: renewing.name }} offer={renewing.renew_as_before}
          onClose={(arg) => { setRenewing(null); if (arg && arg.reload) onRetry(); }}   // a refusal: the page reads everything again
          onDone={onRetry}   // a renewal changes the lists, the summary and the Didn't renew card: the page reloads them all
        />
      )}
    </Card>
  );
};

/**
 * "Didn't renew": the people back on Free in the last 30 days, newest first, as cards at every width (it sits in a
 * half-width column). It shows the first few; "See all <n>" loads the rest in pages of 50.
 */
export const LapsedCard = ({ token, reloadKey, onOpenUser, onRetry }) => {
  const [state, setState] = useState({ key: null, items: null, total: 0, error: null });
  const [more, setMore] = useState(NO_MORE);
  const [expandedKey, setExpandedKey] = useState(null);
  const moreCtl = useRef(null);
  const key = String(reloadKey);
  const loading = state.key !== key;
  const loadingMore = more.key === key && more.busy;
  const moreError = more.key === key ? more.error : '';
  const expanded = expandedKey === key;

  useEffect(() => {
    const ctl = new AbortController();
    getLapsed(token, 30, 0, PREVIEW_SIZE, ctl.signal)
      .then((r) => {
        setState({ key, items: Array.isArray(r?.items) ? r.items : [], total: Number(r?.total) || 0, error: null });
      })
      .catch((err) => {
        if (ctl.signal.aborted) return;
        console.error(err);
        setState({ key, items: null, total: 0, error: failText(err, 'Failed to load the people who did not renew') });
      });
    return () => {
      ctl.abort();
      moreCtl.current?.abort();
    };
  }, [token, key]);

  const items = loading ? null : state.items;
  const error = loading ? null : state.error;

  const loadMore = async () => {
    if (loadingMore || !items) return;
    const keyAtStart = state.key;
    const ctl = new AbortController();
    moreCtl.current = ctl;
    setMore({ key: keyAtStart, busy: true, error: '' });
    try {
      const r = await getLapsed(token, 30, items.length, PAGE_SIZE, ctl.signal);
      const page = Array.isArray(r?.items) ? r.items : [];
      setState((s) => (s.key === keyAtStart ? { ...s, items: appendUnique(s.items, page), total: Number(r?.total) || s.total } : s));
      setExpandedKey(keyAtStart);
      setMore({ key: keyAtStart, busy: false, error: '' });
    } catch (err) {
      if (ctl.signal.aborted) {
        // The list went away (or the token rotated) mid-request: don't leave the button busy for the same key.
        setMore((m) => (m.key === keyAtStart ? NO_MORE : m));
        return;
      }
      setMore({ key: keyAtStart, busy: false, error: failText(err, 'Failed to load more') });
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
          <ul className="list-none m-0 p-0 flex flex-col gap-2.5">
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

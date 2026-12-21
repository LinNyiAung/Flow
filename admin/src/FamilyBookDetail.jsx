import { useCallback, useEffect, useState } from 'react';
import { ChevronRight, ExternalLink } from 'lucide-react';
import { getCurrencies, getFamilyBook } from './api';
import { actionErrorMessage } from './refusals';
import { PLAN_TONE, planLabel } from './planLabels';
import { deletionsText, inviteStatusText, roleBadgeText, roleLine } from './familyBooksShared';
import { fmtCount, fmtUsdExact } from './numbers';
import { initials } from './people';
import { fmtDay } from './yangonTime';
import { Badge, Button, Card, DataTable, EmptyState, ErrorState, ReloadButton, Skeleton, cx } from './kit';

const FIRST_LINE = 'Each item is listed for the family in the app under Family \u203A Deleted items.';

function Heading({ title, sub, actions }) {
  return (
    <header className="flex flex-wrap items-center justify-between gap-4">
      <div className="flex flex-col gap-1.5 min-w-0">
        <h1 className="m-0 text-[22px] md:text-[28px] leading-tight font-extrabold tracking-[-0.4px] text-ink break-words">{title}</h1>
        {sub}
      </div>
      {actions}
    </header>
  );
}

function MemberRow({ m }) {
  const former = m.status === 'former';
  const badge = roleBadgeText(m);
  return (
    <li className={cx('flex items-center gap-3 py-2.5 border-b border-line-soft last:border-b-0 min-w-0', former && 'opacity-70')}>
      <span aria-hidden="true" className="flex-shrink-0 w-9 h-9 rounded-full bg-jade-container text-jade inline-flex items-center justify-center text-[13px] font-extrabold">
        {initials(m.display_name)}
      </span>
      <div className="flex-1 min-w-0 flex flex-col gap-px">
        <span className="font-bold text-ink text-sm break-words">{m.display_name || 'Unnamed'}</span>
        <span className="text-xs text-muted break-words">{roleLine(m)}</span>
      </div>
      {badge && <Badge tone={m.kind === 'placeholder' ? 'gold' : m.role === 'owner' ? 'jade' : m.role === 'admin' ? 'blue' : 'grey'}>{badge}</Badge>}
    </li>
  );
}

/**
 * One family book, read-only. Shows the shape of the family (members, plan, invites) and what members deleted as counts
 * only (never a title, an amount or a snapshot). `onOpenUser(id)` opens the owner's page; a held (deleted) owner has no
 * page, so a grey "Deleted" badge is shown instead.
 */
const FamilyBookDetail = ({ token, familyId, onBack, onOpenUser, refreshSignal = 0 }) => {
  const [reloads, setReloads] = useState(0);
  const refreshKey = `${refreshSignal}|${reloads}`;
  const [state, setState] = useState({ key: null, data: null, error: null, gone: false });
  const [currencyName, setCurrencyName] = useState(null);
  const reload = useCallback(() => setReloads((k) => k + 1), []);

  useEffect(() => {
    let cancelled = false;
    getFamilyBook(token, familyId)
      .then((data) => { if (!cancelled) setState({ key: refreshKey, data, error: null, gone: false }); })
      .catch((err) => {
        if (cancelled) return;
        const gone = err?.detail?.code === 'family_not_found';
        // A failed reload keeps what is on screen, unless the family is gone.
        setState((s) => ({ key: refreshKey, data: gone ? null : s.data, error: actionErrorMessage(err, 'Failed to load this family book'), gone }));
      });
    return () => { cancelled = true; };
  }, [token, familyId, refreshKey]);

  const data = state.data;
  const loading = state.key !== refreshKey;
  const code = data?.family?.currency;

  // The currency's name comes from the public list; if it can't be read the code is shown.
  useEffect(() => {
    if (!code) return undefined;
    let cancelled = false;
    getCurrencies()
      .then((r) => {
        const found = (Array.isArray(r?.items) ? r.items : Array.isArray(r) ? r : []).find((c) => c.code === code);
        if (!cancelled) setCurrencyName(found?.name || null);
      })
      .catch(() => { if (!cancelled) setCurrencyName(null); });
    return () => { cancelled = true; };
  }, [code]);

  const breadcrumb = (
    <nav aria-label="Breadcrumb" className="flex items-center gap-1.5 text-[13px] font-semibold text-muted min-w-0">
      <button type="button" onClick={onBack}
        className="bg-transparent border-0 p-0 font-semibold text-jade cursor-pointer hover:underline focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-jade rounded">
        Family books
      </button>
      <ChevronRight size={14} aria-hidden="true" className="flex-shrink-0" />
      <span className="text-ink truncate" aria-current="page">{data?.family?.name ?? 'Family book'}</span>
    </nav>
  );

  if (!data) {
    return (
      <div className="animate-slideIn flex flex-col gap-6">
        {breadcrumb}
        {state.error && !loading ? (
          state.gone
            ? <EmptyState title={state.error} action={<Button size="sm" onClick={onBack}>Back to Family books</Button>} />
            : <ErrorState title={state.error} onRetry={reload} />
        ) : (
          <div aria-busy="true" aria-label="Loading family book" className="flex flex-col gap-3">
            <Skeleton className="h-8 w-1/3" />
            <Skeleton className="h-32 w-full" />
            <Skeleton className="h-24 w-full" />
          </div>
        )}
      </div>
    );
  }

  const { family, owner, limits, members, deletions, invites } = data;
  const active = members.filter((m) => m.status !== 'former');
  const former = members.filter((m) => m.status === 'former');
  const ordered = [...active, ...former];

  const ownerAction = !owner
    ? <span className="text-sm text-muted">No owner</span>
    : owner.held
      ? <Badge tone="grey">Deleted</Badge>
      : <Button size="sm" icon={ExternalLink} onClick={() => onOpenUser(owner.user_id)}>Open owner</Button>;

  return (
    <div className="animate-slideIn flex flex-col gap-6">
      {breadcrumb}
      <Heading
        title={family.name}
        sub={(
          <div className="flex flex-wrap items-center gap-2 text-sm text-muted min-w-0">
            <span>Started {fmtDay(family.created_at)} &middot; {currencyName || String(family.currency || '').toUpperCase()}</span>
            <Badge tone={PLAN_TONE[family.plan] ?? 'blue'}>{planLabel(family.plan)}</Badge>
            {family.read_only && <Badge tone="grey">Read-only</Badge>}
            {family.over_limit && <Badge tone="gold">Over the plan&rsquo;s limit</Badge>}
          </div>
        )}
        actions={(
          <div className="flex flex-wrap items-center gap-2">
            <ReloadButton onClick={reload} loading={loading} />
          </div>
        )}
      />
      {state.error && !loading && <ErrorState title={state.error} onRetry={reload} />}

      <div className="flex flex-wrap gap-4 items-start">
        <div className="flex-[2_1_480px] min-w-0 flex flex-col gap-4">
          <Card
            title="Members"
            subtitle={family.read_only ? undefined : `The plan allows ${limits.max_members} ${limits.max_members === 1 ? 'member' : 'members'} and ${limits.max_placeholders} ${limits.max_placeholders === 1 ? 'placeholder' : 'placeholders'}.`}
            actions={ownerAction}
          >
            {ordered.length === 0 ? (
              <EmptyState title="No members" />
            ) : (
              <ul className="list-none m-0 p-0 flex flex-col">
                {ordered.map((m) => <MemberRow key={m.id} m={m} />)}
              </ul>
            )}
            <div className="text-[13px] text-muted">AI cost this month: {fmtUsdExact(data.ai_cost_month)}</div>
          </Card>

          <Card title="Invites" subtitle={family.name} padded={false}>
            {invites.length === 0 ? (
              <div className="p-5 pt-0"><EmptyState title="No invites" /></div>
            ) : (
              <>
                <div className="hidden md:block border-t border-line">
                  <DataTable minWidth={560} aria-label="Invites">
                    <thead>
                      <tr>
                        <th scope="col">Sent to</th>
                        <th scope="col">Status</th>
                        <th scope="col">Invited by</th>
                      </tr>
                    </thead>
                    <tbody>
                      {invites.map((inv) => (
                        <tr key={inv.id}>
                          <td className="break-all">
                            {inv.email || <span className="text-muted">&mdash;</span>}
                            {inv.linked_to && <span className="text-muted"> as {inv.linked_to}</span>}
                          </td>
                          <td>{inviteStatusText(inv)}</td>
                          <td className="break-words">{inv.invited_by || <span className="text-muted">&mdash;</span>}</td>
                        </tr>
                      ))}
                    </tbody>
                  </DataTable>
                </div>
                <ul className="md:hidden list-none m-0 p-3 flex flex-col gap-2.5 border-t border-line">
                  {invites.map((inv) => (
                    <li key={inv.id} className="flex flex-col gap-1 p-3.5 rounded-[14px] bg-card border border-line min-w-0 text-sm">
                      <span className="font-semibold text-ink break-all">
                        {inv.email || '\u2014'}{inv.linked_to ? ` as ${inv.linked_to}` : ''}
                      </span>
                      <span className="text-body">{inviteStatusText(inv)}</span>
                      <span className="text-xs text-muted break-words">Invited by {inv.invited_by || '\u2014'}</span>
                    </li>
                  ))}
                </ul>
              </>
            )}
          </Card>
        </div>

        <div className="flex-[1_1_300px] min-w-0 flex flex-col gap-4">
          <Card title="Recently deleted in this book" subtitle="Helps answer &ldquo;who deleted my entry?&rdquo;">
            <div className="text-sm font-semibold text-ink break-words">{deletionsText(deletions)}</div>
            {deletions.by_member.length > 0 && (
              <div className="flex flex-col gap-1">
                <div className="text-[13px] font-bold text-body">By who</div>
                <ul className="list-none m-0 p-0 flex flex-col">
                  {deletions.by_member.map((b) => (
                    <li key={b.member_id} className="flex items-center justify-between gap-3 py-1.5 border-b border-line-soft last:border-b-0 text-sm min-w-0">
                      <span className="text-body break-words min-w-0">{b.display_name || 'Unnamed'}</span>
                      <span className="font-semibold text-ink tabular-nums">{fmtCount(b.count)}</span>
                    </li>
                  ))}
                </ul>
              </div>
            )}
            <div className="text-xs text-muted">{FIRST_LINE}</div>
          </Card>
        </div>
      </div>
    </div>
  );
};

export default FamilyBookDetail;

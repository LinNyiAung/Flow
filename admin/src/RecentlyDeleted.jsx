import { useCallback, useEffect, useState } from 'react';
import { ChevronRight, RotateCcw, Trash2, Users } from 'lucide-react';
import { getDeletedUsers, removeUserNow, restoreUser } from './api';
import { useConfirm, useNotify } from './ui';
import ActionModal from './ActionModal';
import { useDiscardClose } from './useDiscardClose';
import { actionErrorMessage } from './refusals';
import { personInitials } from './people';
import { planLabel, PLAN_TONE } from './planLabels';
import {
  HOLD_DAYS, daysLeftText, daysTone, deletedByText, removalLine, sameEmail, stateMovedOn, yangonDay,
} from './deletedShared';
import {
  ActionMenu, Badge, Button, Card, DataTable, EmptyState, ErrorState, NoteBar, PageHeader, ReloadButton, Skeleton, TextField, cx,
} from './kit';

const shownName = (item) => item.name || item.email;

function Avatar({ item }) {
  return (
    <span aria-hidden="true" className="flex-shrink-0 w-8 h-8 rounded-full bg-jade-container text-jade inline-flex items-center justify-center text-[11px] font-extrabold">
      {personInitials(item.name, item.email)}
    </span>
  );
}

function PersonCell({ item }) {
  return (
    <div className="flex items-center gap-2.5 min-w-0">
      <Avatar item={item} />
      <div className="flex flex-col gap-px min-w-0">
        <span className="font-bold text-ink break-words">{shownName(item)}</span>
        {item.name && <span className="text-xs text-muted break-all">{item.email}</span>}
      </div>
    </div>
  );
}

function PlanBadge({ plan }) {
  return <Badge tone={PLAN_TONE[plan] ?? 'blue'}>{planLabel(plan)}</Badge>;
}

// "29 days" (gold at 7 or fewer) with the day it ends on, which is the Yangon day the Activity log names.
function DaysLeft({ item }) {
  return (
    <div className="flex flex-col gap-px">
      <span className={cx('font-bold', daysTone(item.days_left) === 'gold' ? 'text-gold' : 'text-ink')}>{daysLeftText(item.days_left)}</span>
      <span className="text-xs text-muted whitespace-nowrap">{yangonDay(item.removed_on)}</span>
    </div>
  );
}

function DeletedBy({ item }) {
  return (
    <div className="flex flex-col gap-px min-w-0">
      <span className="text-ink break-words">{deletedByText(item)}</span>
      <span className="text-xs text-muted whitespace-nowrap">{yangonDay(item.deleted_at)}</span>
    </div>
  );
}

// The pop-up for "Remove for good now": the person's email is typed to confirm (case and spaces ignored, as the server does).
function RemoveDialog({ item, onClose, onRemove }) {
  const [typed, setTyped] = useState('');
  const requestClose = useDiscardClose(typed.trim() !== '', onClose, 'You have typed an email and nobody is removed yet.');
  return (
    <ActionModal title={`Remove ${shownName(item)} for good?`} confirmLabel="Remove for good" tone="danger" icon={Trash2}
      errorText="Failed to remove this person" canConfirm={sameEmail(typed, item.email)}
      onConfirm={() => onRemove(item, typed)} onClose={requestClose}>
      <p className="m-0 break-words">Their account and their own book, with its entries and goals, are deleted now. Entries they added to a family book stay in that family, unless no one else in it has an account: then that family book is removed too. This can&apos;t be undone.</p>
      <TextField label="Type their email to confirm" value={typed} onChange={(e) => setTyped(e.target.value)}
        autoFocus autoComplete="off" hint={item.email} />
    </ActionModal>
  );
}

/**
 * Users › Recently deleted (super admins; reached from the Users page, not the sidebar). The accounts an admin deleted,
 * held for 30 days: Restore brings one back as it is, "Remove for good now" deletes it at once (typed email), and the
 * server removes the rest when the days run out. `onBack` returns to the Users list.
 */
export default function RecentlyDeleted({ token, onBack }) {
  const notify = useNotify();
  const askConfirm = useConfirm();
  const [refreshKey, setRefreshKey] = useState(0);
  const [data, setData] = useState({ key: null, items: [], error: null });
  const [removing, setRemoving] = useState(null); // the person whose "Remove for good now" pop-up is open

  const loading = data.key !== refreshKey;
  const reload = useCallback(() => setRefreshKey((k) => k + 1), []);

  useEffect(() => {
    let cancelled = false;
    getDeletedUsers(token)
      .then((r) => { if (!cancelled) setData({ key: refreshKey, items: Array.isArray(r?.items) ? r.items : [], error: null }); })
      .catch((err) => {
        if (cancelled) return;
        // A failed reload keeps the rows already on screen.
        setData((d) => ({ key: refreshKey, items: d.items, error: actionErrorMessage(err, 'Failed to load Recently deleted') }));
      });
    return () => { cancelled = true; };
  }, [token, refreshKey]);

  const doRestore = async (item) => {
    const done = await askConfirm({
      title: `Restore ${shownName(item)}?`,
      message: 'Their account and books come back as they are now. They sign in again themselves.',
      confirmLabel: 'Restore',
      tone: 'warning',
      errorText: 'Failed to restore this person',
      run: async () => {
        try {
          await restoreUser(token, item.id);
        } catch (err) {
          if (stateMovedOn(err)) reload();
          throw new Error(actionErrorMessage(err, 'Failed to restore this person'));
        }
      },
    });
    if (!done) return;
    notify('success', `${item.email} restored. They sign in again themselves.`);
    reload();
  };

  // `typed` is what the admin typed: the server checks it against the person's email (the real gate).
  const doRemove = async (item, typed) => {
    try {
      await removeUserNow(token, item.id, typed);
    } catch (err) {
      if (stateMovedOn(err)) { // nothing left to remove: close the pop-up and show why
        setRemoving(null);
        reload();
        notify('error', actionErrorMessage(err, 'Failed to remove this person'));
        return;
      }
      throw new Error(actionErrorMessage(err, 'Failed to remove this person'));
    }
    setRemoving(null);
    notify('success', `${item.email} removed for good.`);
    reload();
  };

  const menu = (item) => (
    <ActionMenu label={`More for ${shownName(item)}`}
      items={[{ key: 'remove', label: 'Remove for good now', icon: Trash2, danger: true, onSelect: () => setRemoving(item) }]} />
  );

  const items = data.items;
  const failed = data.error && !loading;
  const firstLoad = loading && items.length === 0;

  return (
    <div className="animate-slideIn flex flex-col gap-6">
      <div className="flex flex-col gap-4">
        <nav aria-label="Breadcrumb" className="flex items-center gap-1.5 text-[13px] font-semibold text-muted min-w-0">
          <button type="button" onClick={onBack}
            className="bg-transparent border-0 p-0 font-semibold text-jade cursor-pointer hover:underline focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-jade rounded">
            Users
          </button>
          <ChevronRight size={14} aria-hidden="true" className="flex-shrink-0" />
          <span className="text-ink truncate" aria-current="page">Recently deleted</span>
        </nav>
        <PageHeader
          group="People"
          title="Recently deleted"
          description="People an admin deleted in the last 30 days. Restore brings back their account and books as they are."
          actions={<ReloadButton onClick={reload} loading={loading} />}
        />
      </div>

      {failed && <ErrorState title={data.error} onRetry={reload} />}

      {!(failed && items.length === 0) && (
        <Card title={`Deleted in the last ${HOLD_DAYS} days`} subtitle="Hidden from the app and from Users. Removed for good when the days run out." padded={false}>
          {firstLoad ? (
            <div aria-busy="true" aria-label="Loading deleted people" className="flex flex-col gap-3 p-5 border-t border-line">
              <Skeleton className="h-4 w-1/3" />
              <Skeleton className="h-4 w-2/3" />
              <Skeleton className="h-4 w-1/2" />
            </div>
          ) : items.length === 0 ? (
            <div className="p-4 pt-0"><EmptyState icon={Users} title="Nobody was deleted in the last 30 days." /></div>
          ) : (
            <>
              <div className="hidden md:block border-t border-line">
                <DataTable minWidth={900} aria-label="Recently deleted people">
                  <thead>
                    <tr>
                      <th scope="col">Person</th>
                      <th scope="col">Plan</th>
                      <th scope="col">Removed for good in</th>
                      <th scope="col">Deleted by</th>
                      <th scope="col">Reason</th>
                      <th scope="col" className="!text-right"><span className="sr-only">Actions</span></th>
                    </tr>
                  </thead>
                  <tbody>
                    {items.map((item) => (
                      <tr key={item.id}>
                        <td><PersonCell item={item} /></td>
                        <td><PlanBadge plan={item.plan} /></td>
                        <td><DaysLeft item={item} /></td>
                        <td><DeletedBy item={item} /></td>
                        <td className="max-w-[240px] break-words">{item.reason || ''}</td>
                        <td>
                          <div className="flex items-center justify-end gap-2">
                            <Button size="sm" icon={RotateCcw} aria-label={`Restore ${shownName(item)}`} onClick={() => doRestore(item)}>Restore</Button>
                            {menu(item)}
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </DataTable>
              </div>

              {/* Phones: one card per person (PhoneDeletedPeople). */}
              <ul className="md:hidden list-none m-0 p-3 flex flex-col gap-2.5 border-t border-line">
                {items.map((item) => (
                  <li key={item.id} className="flex flex-col gap-3 p-3.5 rounded-[14px] bg-card border border-line min-w-0">
                    <div className="flex items-start justify-between gap-2.5 min-w-0">
                      <PersonCell item={item} />
                      <PlanBadge plan={item.plan} />
                    </div>
                    <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-[13px]">
                      <span className={cx('font-bold', daysTone(item.days_left) === 'gold' ? 'text-gold' : 'text-ink')}>{daysLeftText(item.days_left) === 'Today' ? 'Removes today' : `${daysLeftText(item.days_left)} left`}</span>
                      <span className="text-xs text-muted">{removalLine(item.removed_on)}</span>
                    </div>
                    <div className="text-xs text-muted break-words">
                      Deleted by {deletedByText(item)} on {yangonDay(item.deleted_at)}
                      {item.reason ? <span className="block mt-1 text-body">{item.reason}</span> : null}
                    </div>
                    <div className="flex flex-wrap items-center gap-2">
                      <Button size="sm" icon={RotateCcw} aria-label={`Restore ${shownName(item)}`} onClick={() => doRestore(item)}>Restore</Button>
                      {menu(item)}
                    </div>
                  </li>
                ))}
              </ul>
            </>
          )}
        </Card>
      )}

      <div className="flex flex-col gap-2.5">
        <NoteBar>Restoring signs nothing back in by itself; they sign in again as usual.</NoteBar>
        <NoteBar>People who delete their own account in the app are removed at once and are not listed here.</NoteBar>
      </div>

      {removing && <RemoveDialog item={removing} onClose={() => setRemoving(null)} onRemove={doRemove} />}
    </div>
  );
}

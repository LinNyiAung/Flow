import { useCallback, useEffect, useMemo, useState } from 'react';
import { ListChecks, Pencil, Plus, Send, Trash2 } from 'lucide-react';
import { canWrite, deleteGroup, getGroups, getTags } from './api';
import { Button, Card, DataTable, EmptyState, ErrorState, IconButton, PageHeader, ReloadButton, Skeleton, cx } from './kit';
import GroupEditor from './GroupEditor';
import { lastUsedText, ruleText, scheduledNote } from './groupsShared';
import { peopleCount } from './people';
import { actionErrorMessage } from './refusals';
import { useConfirm, useNotify } from './ui';

const linkFocus = 'focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-jade';

function GroupsSkeleton() {
  return (
    <div aria-busy="true" aria-label="Loading saved groups" className="flex flex-col">
      {Array.from({ length: 4 }, (_, i) => (
        <div key={i} className="flex items-center gap-4 px-4 py-4 border-b border-line-soft last:border-b-0">
          <Skeleton className="h-4 w-1/5" />
          <Skeleton className="h-4 flex-1" />
          <Skeleton className="h-4 w-16 hidden md:block" />
        </div>
      ))}
    </div>
  );
}

// The count opens the Users list filtered by the group, so what the number means can be checked.
function CountLink({ group, onOpenUsers }) {
  return (
    <button type="button" onClick={() => onOpenUsers(group.id)} aria-label={`Show the ${peopleCount(group.count)} in ${group.name} on Users`}
      className={cx('bg-transparent border-0 p-0 font-bold text-jade text-left cursor-pointer hover:underline rounded', linkFocus)}>
      {Number(group.count).toLocaleString('en-US')}
    </button>
  );
}

function RowActions({ group, onBroadcast, onEdit, onDelete }) {
  return (
    <div className="flex items-center gap-1.5">
      <Button size="sm" icon={Send} onClick={() => onBroadcast(group.id)} aria-label={`Broadcast to ${group.name}`}>Broadcast</Button>
      <IconButton size="sm" icon={Pencil} label={`Edit ${group.name}`} onClick={() => onEdit(group)} />
      <IconButton size="sm" icon={Trash2} label={`Delete ${group.name}`} onClick={() => onDelete(group)} className="!text-red" />
    </div>
  );
}

/**
 * Messaging > Saved groups. Groups of people kept as rules (never as a list of people) for Broadcast and the Users filter.
 * Admins make, edit, delete and broadcast to them; moderators only read. The People column is everyone who matches now,
 * suspended accounts too, exactly what Users shows when filtered by the group; a broadcast leaves suspended people out.
 */
export default function SavedGroups({ token, adminRole, onBroadcast, onOpenUsers }) {
  const writable = canWrite(adminRole);
  const notify = useNotify();
  const askConfirm = useConfirm();
  const [refreshKey, setRefreshKey] = useState(0);
  const [data, setData] = useState({ key: null, groups: null, tags: [], error: null });
  const [editor, setEditor] = useState(null);   // null | { group: null } (new) | { group } (edit)

  const loading = data.key !== refreshKey;
  const reload = useCallback(() => setRefreshKey((k) => k + 1), []);

  useEffect(() => {
    const ctrl = new AbortController();
    // The tag names are needed to write a tag rule: without them it would read "Deleted tag" wrongly, so both must load.
    Promise.all([getGroups(token, ctrl.signal), getTags(token)])
      .then(([g, t]) => {
        if (ctrl.signal.aborted) return;
        setData({ key: refreshKey, groups: Array.isArray(g?.items) ? g.items : [], tags: Array.isArray(t?.items) ? t.items : [], error: null });
      })
      .catch((err) => {
        if (ctrl.signal.aborted) return;
        // A failed reload keeps the rows already on screen.
        setData((d) => ({ ...d, key: refreshKey, error: actionErrorMessage(err, 'Failed to load saved groups') }));
      });
    return () => ctrl.abort();
  }, [token, refreshKey]);

  const tagNames = useMemo(() => Object.fromEntries(data.tags.map((t) => [t.id, t.name])), [data.tags]);
  const groups = data.groups;
  const failed = data.error && !loading;

  const remove = async (group) => {
    const note = scheduledNote(group.scheduled_broadcasts);
    const ok = await askConfirm({
      title: `Delete “${group.name}”?`,
      message: (
        <>
          Broadcast and Users stop offering it. This can't be undone.
          {note && <span className="block mt-1.5">{note}</span>}
        </>
      ),
      confirmLabel: 'Delete group',
      tone: 'danger',
      errorText: 'Failed to delete the group',
      run: () => deleteGroup(token, group.id),
    });
    if (!ok) return;
    notify('success', `Deleted “${group.name}”.`);
    reload();
  };

  const saved = (group, wasNew) => {
    setEditor(null);
    notify('success', wasNew ? `Made “${group.name}”.` : `Saved “${group.name}”.`);
    reload();
  };

  const actions = { onBroadcast, onEdit: (group) => setEditor({ group }), onDelete: remove };

  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        group="Messaging"
        title="Saved groups"
        description="Groups of people you message often. Use them in Broadcast instead of a whole plan, and in Users to filter the list."
        actions={(
          <>
            {writable && <Button variant="primary" icon={Plus} onClick={() => setEditor({ group: null })}>New group</Button>}
            <ReloadButton onClick={reload} loading={loading} />
          </>
        )}
      />

      {failed && <ErrorState title={data.error} onRetry={reload} />}

      {!(failed && !groups) && (
        <Card padded={false}>
          {groups === null ? (
            <GroupsSkeleton />
          ) : groups.length === 0 ? (
            <div className="p-4">
              <EmptyState icon={ListChecks} title="No saved groups yet."
                text={writable ? 'Make one from rules like “Plus plan ending in 7 days”, then pick it in Broadcast.' : 'An admin can make one.'} />
            </div>
          ) : (
            <div aria-busy={loading ? 'true' : undefined} className={cx('transition-opacity', loading && 'opacity-60')}>
              <div className="hidden md:block">
                <DataTable className="min-w-[760px]" aria-label="Saved groups">
                  <thead>
                    <tr>
                      <th scope="col">Group</th>
                      <th scope="col">Who is in it</th>
                      <th scope="col" className="!text-right">People</th>
                      <th scope="col">Last used</th>
                      {writable && <th scope="col"><span className="sr-only">Actions</span></th>}
                    </tr>
                  </thead>
                  <tbody>
                    {groups.map((g) => (
                      <tr key={g.id}>
                        <td>
                          <div className="flex flex-col gap-px min-w-0">
                            <span className="font-bold text-ink break-words">{g.name}</span>
                            {g.created_by_name && <span className="text-xs text-muted">Made by {g.created_by_name}</span>}
                          </div>
                        </td>
                        <td className="break-words">{ruleText(g.rules, tagNames)}</td>
                        <td className="text-right"><CountLink group={g} onOpenUsers={onOpenUsers} /></td>
                        <td className="whitespace-nowrap">{lastUsedText(g.last_used_at)}</td>
                        {writable && <td><RowActions group={g} {...actions} /></td>}
                      </tr>
                    ))}
                  </tbody>
                </DataTable>
              </div>

              <ul className="md:hidden list-none m-0 p-3 flex flex-col gap-2.5">
                {groups.map((g) => (
                  <li key={g.id} className="flex flex-col gap-2 p-3.5 rounded-[14px] bg-card border border-line min-w-0">
                    <span className="font-bold text-ink break-words">{g.name}</span>
                    <span className="text-[13px] text-body break-words">{ruleText(g.rules, tagNames)}</span>
                    <span className="flex flex-wrap items-center gap-x-2 text-[13px] text-muted">
                      <span><CountLink group={g} onOpenUsers={onOpenUsers} /> {Number(g.count) === 1 ? 'person' : 'people'}</span>
                      <span aria-hidden="true">·</span>
                      <span>{lastUsedText(g.last_used_at)}</span>
                    </span>
                    {writable && <RowActions group={g} {...actions} />}
                  </li>
                ))}
              </ul>
            </div>
          )}
        </Card>
      )}

      {groups && groups.length > 0 && (
        <div className="flex flex-col gap-1 text-[13px] text-muted">
          <p className="m-0">Counts are worked out when the page opens.</p>
          <p className="m-0">
            People is everyone who matches now, suspended accounts included, as the Users list shows it. A broadcast leaves suspended
            people out, so it can reach fewer; Broadcast shows that number when you pick a group.
          </p>
        </div>
      )}

      {editor && (
        <GroupEditor token={token} group={editor.group} tags={data.tags} onClose={() => setEditor(null)} onSaved={saved} />
      )}
    </div>
  );
}

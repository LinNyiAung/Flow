import { useState } from 'react';
import { cancelPlanSchedule, endPlanScheduleNow } from './api';
import { useConfirm, useNotify } from './ui';
import { Button, Card, ErrorState, Skeleton, cx } from './kit';
import { canManageSchedule, scheduleErrorText, scheduleRowText, statusText, statusTone } from './schedulesShared';

const TONE_TEXT = { red: 'text-red', jade: 'text-jade', gold: 'text-gold', blue: 'text-blue', grey: 'text-muted' };
const ACTIVE = ['scheduled', 'running'];

/**
 * The Scheduled changes card on Plans: every schedule that is waiting or running, then those that finished in the last 90
 * days, each with its status and the reason when something went wrong. An admin or super admin gets Cancel (waiting) and
 * End now (running); a schedule with a price needs a super admin; a moderator only reads. `schedules` is null until it
 * loads. `onChanged` runs after an action (worked or refused) so the page reloads the schedules, the Plans values with
 * their base, and the change list. End now puts old values back, so it waits while the page holds unsaved edits (`locked`),
 * as Undo does.
 */
const PlanSchedules = ({ token, role, schedules, error, locked = false, onRetry, onChanged }) => {
  const askConfirm = useConfirm();
  const notify = useNotify();
  const [busyId, setBusyId] = useState(null);   // one action at a time: every button waits for the one in flight

  const act = async (s, { title, message, confirmLabel, request, done }) => {
    if (busyId) return;
    setBusyId(s.id);
    try {
      const ok = await askConfirm({
        title,
        message,
        confirmLabel,
        cancelLabel: 'Keep it',
        tone: 'warning',
        errorText: 'Could not do that.',
        run: async () => {
          try {
            await request(token, s.id);
          } catch (err) {
            onChanged();   // whatever the reason, show what is true now
            throw new Error(scheduleErrorText(err, 'Could not do that.'));
          }
        },
      });
      if (ok) {
        notify('success', done);
        onChanged();
      }
    } finally {
      setBusyId(null);
    }
  };

  const cancel = (s) => act(s, {
    title: `Cancel \u201c${s.name}\u201d?`,
    message: "It hasn't started, so nothing changes in Plans. The schedule is kept in the list as cancelled.",
    confirmLabel: 'Cancel schedule',
    request: cancelPlanSchedule,
    done: `Cancelled \u201c${s.name}\u201d.`,
  });

  const endNow = (s) => act(s, {
    title: `End \u201c${s.name}\u201d now?`,
    message: 'The old values go back now for every field still at the scheduled value. A field someone changed by hand since keeps its value.',
    confirmLabel: 'End now',
    request: endPlanScheduleNow,
    done: `Ended \u201c${s.name}\u201d.`,
  });

  const now = new Date();
  const list = schedules ? [...schedules.filter((s) => ACTIVE.includes(s.status)), ...schedules.filter((s) => !ACTIVE.includes(s.status))] : [];
  const mayWrite = role === 'admin' || role === 'super_admin';

  return (
    <Card title="Scheduled changes" subtitle="Plan changes that start and end on set dates, in Yangon time. Finished ones stay here for 90 days." padded>
      {error && <ErrorState title="Couldn't load this" text={error} onRetry={onRetry} />}
      {!error && schedules === null && (
        <div aria-busy="true" className="flex flex-col gap-3">
          <Skeleton className="h-4 w-1/3" />
          <Skeleton className="h-3 w-2/3" />
        </div>
      )}
      {!error && schedules !== null && list.length === 0 && (
        <p className="m-0 text-sm text-muted">
          No scheduled changes.{mayWrite ? ' Edit the values above, then pick Schedule\u2026 to start them on a date.' : ''}
        </p>
      )}
      {locked && mayWrite && list.some((s) => s.status === 'running' && canManageSchedule(s, role)) && (
        <p className="m-0 text-xs leading-normal text-muted">Save or discard your edits first, then you can end a running schedule.</p>
      )}
      {list.length > 0 && (
        <ul className="list-none m-0 p-0" aria-label="Scheduled changes">
          {list.map((s) => {
            const manage = canManageSchedule(s, role);
            const button = s.status === 'scheduled' ? { label: 'Cancel', run: cancel } : s.status === 'running' ? { label: 'End now', run: endNow } : null;
            return (
              <li key={s.id} className="flex flex-wrap items-start justify-between gap-x-4 gap-y-2 py-3 border-t border-line-soft first:border-t-0 first:pt-0">
                <div className="min-w-0 flex-1 basis-[260px] flex flex-col gap-1">
                  <span className="text-sm text-ink break-words">{scheduleRowText(s)}</span>
                  <span className={cx('text-xs font-semibold break-words', TONE_TEXT[statusTone(s)])}>{statusText(s, now)}</span>
                  {button && mayWrite && !manage && (
                    <span className="text-xs text-muted">Only a super admin can {button.label.toLowerCase()} a schedule with a price.</span>
                  )}
                </div>
                {button && manage && (
                  <Button size="sm" onClick={() => button.run(s)} busy={busyId === s.id}
                    disabled={busyId !== null || (locked && button.run === endNow)}
                    title={locked && button.run === endNow ? 'Save or discard your edits first' : undefined}>
                    {button.label}
                  </Button>
                )}
              </li>
            );
          })}
        </ul>
      )}
    </Card>
  );
};

export default PlanSchedules;

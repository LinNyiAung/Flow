import { useRef, useState } from 'react';
import { AlertTriangle, CalendarClock } from 'lucide-react';
import { createPlanSchedule } from './api';
import { Button, Modal, TextField } from './kit';
import { changedSinceSave } from './changesShared';
import {
  yangonStartIso, lastDayEnd, maxLastDay, sentenceChanges, scheduleSentence, scheduleProblems, hasPriceChange,
  hasUnschedulable, canSchedulePrice, scheduleErrorText,
} from './schedulesShared';
import { useDiscardClose } from './useDiscardClose';
import { dayKey, fmtYangonSchedule, fmtYangonWeekdayDay } from './yangonTime';

const NAME_MAX = 60;

/**
 * "Schedule these changes": the whole edited Plans form (`body`, with its base) is sent with a name, a start (a Yangon date
 * and time) and an optional last day. `changes` is the form's diff (plansDiff) for the words. A plain admin can't schedule a
 * price (the server refuses), so with a price in the form there is only a note. `onScheduled(schedule)` runs after it
 * worked; `onReload` (the page reloads its values) is offered when the page was out of date (409 changed_since).
 */
const ScheduleChangeDialog = ({ token, role, changes, body, onClose, onScheduled, onReload }) => {
  const [startDay, setStartDay] = useState('');
  const [startTime, setStartTime] = useState('00:00');
  const [lastDay, setLastDay] = useState('');
  const [name, setName] = useState('');
  const [touched, setTouched] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [stale, setStale] = useState('');
  const sending = useRef(false);   // a second click before the first answer does nothing

  const requestClose = useDiscardClose(touched, onClose, 'You have typed a schedule, and nothing is scheduled yet.');

  const count = changes.length;
  const priceBlocked = hasPriceChange(changes) && !canSchedulePrice(role);
  const contactBlocked = hasUnschedulable(changes);
  const start = startDay ? yangonStartIso(startDay, startTime) : '';
  const problems = scheduleProblems({ start, lastDay, name });
  const sentence = scheduleSentence(sentenceChanges(changes), startDay, lastDay);
  const canSubmit = !priceBlocked && !contactBlocked && problems.length === 0 && !stale;

  const edit = (setter) => (e) => { setter(e.target.value); setTouched(true); setError(''); };

  const submit = async () => {
    if (sending.current || !canSubmit) return;
    sending.current = true;
    setBusy(true);
    setError('');
    try {
      const schedule = await createPlanSchedule(token, {
        ...body, name: name.trim(), starts_at: yangonStartIso(startDay, startTime), last_day: lastDay || null,
      });
      onScheduled(schedule);
    } catch (err) {
      const old = changedSinceSave(err);
      if (old) setStale(old);
      else setError(scheduleErrorText(err, 'Failed to schedule the changes'));
      sending.current = false;
      setBusy(false);
    }
  };

  const today = dayKey(new Date());

  return (
    <Modal
      title="Schedule these changes"
      size="md"
      onClose={busy ? () => {} : requestClose}
      closeOnBackdrop={false}
      footer={(
        <>
          <Button onClick={requestClose} disabled={busy}>{priceBlocked ? 'Close' : 'Cancel'}</Button>
          {!priceBlocked && (
            <Button variant="primary" icon={CalendarClock} onClick={submit} busy={busy} disabled={!canSubmit}>Schedule</Button>
          )}
        </>
      )}
    >
      <p className="m-0 leading-[1.55] break-words">
        {count === 1
          ? 'Pick when the change starts. You can also end it on a date, and the old value comes back by itself.'
          : `Pick when the ${count} changes start. You can also end them on a date, and the old values come back by themselves.`}
      </p>

      {priceBlocked && (
        <div role="note" className="flex items-start gap-2 p-3 bg-gold-container text-gold rounded-xl text-[13px] font-medium">
          <AlertTriangle size={15} aria-hidden="true" className="flex-shrink-0 mt-px" />
          <span className="min-w-0 break-words">Only a super admin can schedule a price change. Take the price edits out of the form, or ask a super admin.</span>
        </div>
      )}
      {!priceBlocked && contactBlocked && (
        <div role="note" className="flex items-start gap-2 p-3 bg-gold-container text-gold rounded-xl text-[13px] font-medium">
          <AlertTriangle size={15} aria-hidden="true" className="flex-shrink-0 mt-px" />
          <span className="min-w-0 break-words">A contact text can&apos;t be scheduled. Save the contact changes on their own, then schedule the rest.</span>
        </div>
      )}

      {!priceBlocked && (
        <>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            <TextField label="Start" type="date" value={startDay} min={today} disabled={busy}
              hint="Yangon time" onChange={edit(setStartDay)} />
            <TextField label="Time" type="time" value={startTime} disabled={busy}
              onChange={(e) => { setStartTime(e.target.value || '00:00'); setTouched(true); setError(''); }} />
          </div>
          <TextField label="Last day (optional)" type="date" value={lastDay} disabled={busy}
            min={startDay || today} max={startDay ? maxLastDay(startDay) : undefined}
            hint={lastDay
              ? `Ends after ${fmtYangonWeekdayDay(yangonStartIso(lastDay))}: the old values come back at ${fmtYangonSchedule(lastDayEnd(lastDay))} Yangon time.`
              : 'Leave it empty to keep the new values until you change them. The last day is the final day they apply, and at most 366 days after the start.'}
            onChange={edit(setLastDay)} />
          <TextField label="Name" value={name} maxLength={NAME_MAX} disabled={busy} placeholder="Thingyan offer"
            hint="Shown in the Changes list and the Activity log" onChange={edit(setName)} />

          {sentence && <p className="m-0 text-[13px] text-body font-medium leading-normal break-words">{sentence}</p>}
          <p className="m-0 text-xs text-muted leading-normal">Starts within a couple of minutes of the time you pick.</p>

          {touched && problems.length > 0 && (
            <div className="p-3 bg-gold-container text-gold rounded-xl text-xs font-medium space-y-1">
              {problems.map((p) => (
                <div key={p} className="flex items-start gap-1.5 min-w-0">
                  <AlertTriangle size={14} aria-hidden="true" className="flex-shrink-0 mt-px" />
                  <span className="min-w-0 break-words">{p}</span>
                </div>
              ))}
            </div>
          )}
        </>
      )}

      {stale && (
        <div role="alert" className="flex flex-wrap items-center gap-3 px-4 py-3 bg-gold-container text-gold rounded-xl text-[13px] font-medium">
          <span className="min-w-0 flex-1 basis-[200px] break-words">{stale}</span>
          <Button size="sm" onClick={onReload}>Reload</Button>
        </div>
      )}
      {error && <div role="alert" className="text-xs text-red break-words">{error}</div>}
    </Modal>
  );
};

export default ScheduleChangeDialog;

import { useState } from 'react';
import { CalendarPlus, Plus } from 'lucide-react';
import { giveTrialDays } from './api';
import { Button, Modal, TextField, cx } from './kit';
import { trialEndAfter } from './people';
import { actionErrorMessage } from './refusals';
import { planLabel } from './planLabels';
import { useNotify } from './ui';
import { useDiscardClose } from './useDiscardClose';
import { fmtDay, fmtLongDay, fmtWhen } from './yangonTime';

const PRESETS = [7, 14, 30];
const DEFAULT_DAYS = 14;
const MAX_DAYS = 90;

/**
 * "Give <name> more trial days": 7, 14 or 30 days or a number from 1 to 90, the new end date, and an optional reason
 * for the Activity log. The trial stays a trial, so no payment is recorded. `onDone` runs after it worked (the page
 * re-reads the person); a 409 `no_trial` closes the pop-up and `onDone` is called so the page shows the truth.
 */
const TrialDaysDialog = ({ token, user, onClose, onDone }) => {
  const notify = useNotify();
  const [days, setDays] = useState(DEFAULT_DAYS);
  const [custom, setCustom] = useState('');
  const [reason, setReason] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  const dirty = days !== DEFAULT_DAYS || reason.trim() !== '';
  const requestClose = useDiscardClose(dirty, onClose, 'You have typed a reason or changed the days, and nothing is saved yet.');

  const valid = Number.isInteger(days) && days >= 1 && days <= MAX_DAYS;
  const newEnd = valid ? trialEndAfter(user.trial_ends_at, days) : null;

  const pickPreset = (n) => { setDays(n); setCustom(''); };
  const typeDays = (value) => {
    const digits = value.replace(/\D/g, '').slice(0, 3);
    setCustom(digits);
    setDays(digits ? Number(digits) : NaN);
  };

  const submit = async () => {
    if (!valid) return;
    setBusy(true);
    setError('');
    try {
      const result = await giveTrialDays(token, user.id, days, reason.trim());
      notify('success', `Trial now ends ${fmtLongDay(result?.trial_ends_at ?? newEnd)}.`);
      onClose();
      try { await onDone(); } catch { notify('error', 'Done, but the details could not be refreshed. Go back to the list and open this person again.'); }
    } catch (err) {
      const message = actionErrorMessage(err, 'Failed to give the trial days', fmtWhen);
      if (err?.status === 409) {   // the state moved on: show it and close
        onClose();
        notify('error', message);
        try { await onDone(); } catch { /* the notice stays */ }
        return;
      }
      setError(message);
      setBusy(false);
    }
  };

  return (
    <Modal
      title={`Give ${user.name || user.email} more trial days`}
      size="sm"
      onClose={busy ? () => {} : requestClose}
      closeOnBackdrop={false}
      footer={(
        <>
          <Button onClick={requestClose} disabled={busy}>Cancel</Button>
          <Button variant="primary" icon={Plus} onClick={submit} busy={busy} disabled={!valid}>
            {valid ? `Add ${days} ${days === 1 ? 'day' : 'days'}` : 'Add days'}
          </Button>
        </>
      )}
    >
      <div className="flex gap-3.5 items-start">
        <span aria-hidden="true" className="flex-shrink-0 w-10 h-10 rounded-xl bg-jade-container text-jade inline-flex items-center justify-center">
          <CalendarPlus size={20} />
        </span>
        <p className="m-0 leading-[1.55] break-words">
          Their {planLabel(user.subscription_type)} trial ends <b className="text-ink">{fmtDay(user.trial_ends_at)}</b>. Extra days keep it a trial, so no payment is recorded.
        </p>
      </div>

      <div role="group" aria-label="Days to add" className="flex flex-wrap items-center gap-2">
        {PRESETS.map((n) => {
          const on = custom === '' && days === n;
          return (
            <button key={n} type="button" aria-pressed={on} onClick={() => pickPreset(n)} disabled={busy}
              className={cx(
                'h-8 px-3 rounded-lg border text-[13px] font-semibold whitespace-nowrap cursor-pointer transition-colors disabled:opacity-60',
                'focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-jade',
                on ? 'bg-jade-fill border-jade-fill text-on-jade' : 'bg-card border-outline text-ink hover:bg-hover',
              )}>
              {n} days
            </button>
          );
        })}
      </div>

      <TextField label={`Or a number of days (1 to ${MAX_DAYS})`} inputMode="numeric" suffix="days" value={custom} onChange={(e) => typeDays(e.target.value)}
        disabled={busy} error={custom !== '' && !valid ? `Enter a number from 1 to ${MAX_DAYS}.` : undefined} />

      <p className="m-0 text-[13px] text-muted font-medium leading-normal">
        {newEnd ? <>New end date: <b className="text-ink">{fmtLongDay(newEnd)}</b>.</> : 'Pick the number of days.'}
      </p>

      <TextField label="Reason (for the Activity log)" value={reason} onChange={(e) => setReason(e.target.value)} maxLength={200} disabled={busy} />

      {error && <div role="alert" className="text-xs text-red break-words">{error}</div>}
    </Modal>
  );
};

export default TrialDaysDialog;

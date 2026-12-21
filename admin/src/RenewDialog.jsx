import { useState } from 'react';
import { useNotify } from './ui';
import { Button, Modal, TextField } from './kit';
import { ApiError, errorMessage, paymentNote, parseAmount, renewUser } from './api';
import { actionErrorMessage } from './refusals';
import { planLabel } from './planLabels';
import { fmtDay } from './yangonTime';
import { firstName } from './assignShared';
import { endsLine, lastTimeLine, quotedLine, quotedTotal, renewTitle, fillAmountLabel, renewAmountHint } from './renewShared';

/**
 * "Renew Nandar's Plus for 6 months?": the new end, the amount box and Renew. The box starts empty, which records
 * today's list price; the last amount paid is shown beside it for reference only and is never filled in by itself.
 *
 * `person` is { user_id, name }; `offer` is the row's `renew_as_before`; `requestId` closes that upgrade request;
 * `quoted` is the request row (for the "They asked at ..." note and its Use button). `onDone(result)` runs after a
 * renewal. `onClose({ reload: true })` when the offer no longer holds (the list must be read again), `onClose()` else.
 */
export const RenewDialog = ({ token, person, offer, requestId, quoted, onClose, onDone }) => {
  const notify = useNotify();
  const [amount, setAmount] = useState('');   // empty = today's list price (money rule R7)
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  const last = lastTimeLine(offer);
  const asked = quoted ? quotedLine(quoted) : '';
  const useTotal = asked ? quotedTotal(quoted, offer.months) : null;
  const who = firstName(person.name);
  const amountProblem = parseAmount(amount).problem;

  const renew = async () => {
    const received = parseAmount(amount);
    if (received.problem) { setError(received.problem); return; }
    setBusy(true);
    setError('');
    try {
      const result = await renewUser(token, person.user_id, {
        months: offer.months,
        amount_received_mmk: received.value,
        expected_end: offer.current_end ?? null,   // exactly as the server gave it
        upgrade_request_id: requestId,
      });
      notify('success', `Renewed ${who ? `${who}'s ` : ''}${planLabel(offer.plan)} until ${fmtDay(result?.ends_at ?? offer.new_end)}${paymentNote(result?.payment, received.value !== null)}.`);
      if (onDone) onDone(result);
      onClose();
    } catch (err) {
      const text = actionErrorMessage(err, errorMessage(err, 'Failed to renew'));
      if (err instanceof ApiError && err.status === 409) {
        // "changed" or "not_offered": what the page showed is out of date.
        notify('error', text);
        onClose({ reload: true });
      } else {
        setError(text);
        setBusy(false);
      }
    }
  };

  return (
    <Modal
      size="sm" title={renewTitle(person.name, offer.plan, offer.months)} onClose={() => onClose()} closeOnBackdrop={false}
      footer={(
        <>
          <Button variant="ghost" onClick={() => onClose()} disabled={busy}>Cancel</Button>
          <Button variant="primary" onClick={renew} busy={busy}>Renew</Button>
        </>
      )}
    >
      <p className="m-0 text-sm font-semibold text-ink">{endsLine(offer)}</p>
      <TextField
        id={`renew-amount-${person.user_id}`} label="Amount received" suffix="Ks" inputMode="numeric" autoComplete="off"
        placeholder="Optional" value={amount} disabled={busy}
        onChange={(e) => { setAmount(e.target.value); setError(''); }}
        hint={renewAmountHint(offer)}
        error={amountProblem && amount.trim() !== '' ? amountProblem : undefined}
      />
      {last && <p className="m-0 text-[13px] text-muted">{last}. This is for reference; an empty box records today&rsquo;s list price.</p>}
      {asked && (
        <div className="flex flex-wrap items-center gap-2.5">
          <span className="text-[13px] text-body">{asked}</span>
          {useTotal !== null && (
            <Button size="sm" onClick={() => setAmount(String(useTotal))} disabled={busy}>{`${fillAmountLabel(useTotal)} (${offer.months} ${offer.months === 1 ? 'month' : 'months'})`}</Button>
          )}
        </div>
      )}
      {error && <p role="alert" className="m-0 text-sm text-red break-words">{error}</p>}
    </Modal>
  );
};

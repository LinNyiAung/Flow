import { useState } from 'react';
import { CalendarPlus, Mail, Tag as TagIcon } from 'lucide-react';
import { bulkUsers } from './api';
import { Button, Modal, SelectField, Segmented, TextArea, TextField, cx } from './kit';
import { bulkResultText, groupFailures, peopleCount, selectedText, toPeople, yangonTomorrow } from './people';
import { actionErrorMessage, refusalText } from './refusals';
import { useNotify } from './ui';
import { useDiscardClose } from './useDiscardClose';

const MESSAGE_KINDS = [
  { value: 'system_broadcast', label: 'System message' },
  { value: 'admin_announcement', label: 'Announcement' },
];
const PLAN_CHOICES = [{ value: 'plus', label: 'Plus' }, { value: 'pro', label: 'Pro' }];
const PLAN_MODES = [{ value: 'give', label: 'Give a plan' }, { value: 'extend', label: 'Extend a plan' }];
const TAG_MODES = [{ value: 'add', label: 'Add' }, { value: 'remove', label: 'Remove' }];
const MONTHS = Array.from({ length: 12 }, (_, i) => i + 1);

const IconChip = ({ icon }) => {
  const Glyph = icon;
  return (
    <span aria-hidden="true" className="flex-shrink-0 w-10 h-10 rounded-xl bg-jade-container text-jade inline-flex items-center justify-center">
      <Glyph size={20} />
    </span>
  );
};

/**
 * The shell of the three bulk pop-ups: the form as `children`, one "do it" button that names the count, and a result
 * view. `body` is the request (null while the form is not valid). Everyone who was done is reported to `onFinished`
 * at once; when nobody failed the pop-up closes, otherwise it stays open and lists who was skipped and why.
 */
const BulkDialog = ({ token, title, icon, intro, body, confirmLabel, dirty, names, onClose, onFinished, children }) => {
  const notify = useNotify();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [result, setResult] = useState(null);
  const requestClose = useDiscardClose(dirty && !result, onClose, 'You have typed something and nothing has been sent yet.');

  const submit = async () => {
    setBusy(true);
    setError('');
    try {
      const res = await bulkUsers(token, body);
      const done = res?.done ?? [];
      const failed = res?.failed ?? [];
      notify(done.length === 0 ? 'error' : 'success', bulkResultText({ done, failed }));
      onFinished({ done, failed });
      if (failed.length === 0) { onClose(); return; }
      setResult({ done, failed });
    } catch (err) {
      setError(actionErrorMessage(err, 'Failed to run this for the ticked people'));
    }
    setBusy(false);
  };

  const groups = result ? groupFailures(result.failed, names, refusalText) : [];

  return (
    <Modal
      title={title}
      size="sm"
      onClose={busy ? () => {} : requestClose}
      closeOnBackdrop={false}
      footer={result ? (
        <Button variant="primary" onClick={onClose}>Close</Button>
      ) : (
        <>
          <Button onClick={requestClose} disabled={busy}>Cancel</Button>
          <Button variant="primary" onClick={submit} busy={busy} disabled={!body}>{confirmLabel}</Button>
        </>
      )}
    >
      {result ? (
        <div className="flex flex-col gap-3" role="status">
          <p className="m-0 font-semibold text-ink">{bulkResultText(result)}</p>
          {groups.map((group) => (
            <div key={group.reason} className="flex flex-col gap-1 p-3 rounded-xl bg-gold-container text-gold">
              <span className="text-sm font-bold break-words">
                {group.people.length === 1 ? '1 person was skipped' : `${group.people.length} people were skipped`}: {group.text}
              </span>
              <span className="text-[13px] break-words">{group.people.join(', ')}</span>
            </div>
          ))}
          <p className="m-0 text-[13px] text-muted">The people it worked for are no longer ticked. The skipped ones still are.</p>
        </div>
      ) : (
        <>
          <div className="flex gap-3.5 items-start">
            <IconChip icon={icon} />
            <p className="m-0 leading-[1.55] break-words">{intro}</p>
          </div>
          {children}
          {error && <div role="alert" className="text-xs text-red break-words">{error}</div>}
        </>
      )}
    </Modal>
  );
};

const MessageDialog = ({ ids, ...rest }) => {
  const [kind, setKind] = useState('system_broadcast');
  const [title, setTitle] = useState('');
  const [message, setMessage] = useState('');
  const ready = title.trim() !== '' && message.trim() !== '';
  const body = ready ? { user_ids: ids, action: 'message', title: title.trim(), message: message.trim(), notification_type: kind } : null;
  return (
    <BulkDialog
      {...rest}
      title={`Send a message to ${peopleCount(ids.length)}`}
      icon={Mail}
      intro="Each of them gets it in the app and as a notification on their devices. Anyone who is suspended is skipped."
      body={body}
      confirmLabel={toPeople('Send to', ids.length)}
      dirty={title !== '' || message !== ''}
    >
      <div className="flex flex-col gap-1.5">
        <span className="text-xs font-bold text-body">Kind</span>
        <Segmented label="Message type" options={MESSAGE_KINDS} value={kind} onChange={setKind} />
      </div>
      <TextField label="Title" value={title} onChange={(e) => setTitle(e.target.value)} maxLength={100} autoFocus />
      <TextArea label="Message" value={message} onChange={(e) => setMessage(e.target.value)} maxLength={500} rows={3}
        hint={`${message.length} of 500 characters`} />
    </BulkDialog>
  );
};

const PlanDialog = ({ ids, ...rest }) => {
  const [mode, setMode] = useState('give');
  const [plan, setPlan] = useState('plus');
  const [until, setUntil] = useState('');
  const [months, setMonths] = useState(1);
  const give = mode === 'give';
  const min = yangonTomorrow();
  const validUntil = until !== '' && until >= min;
  const planName = plan === 'pro' ? 'Pro' : 'Plus';
  const body = give
    ? (validUntil ? { user_ids: ids, action: 'give_plan', plan, until } : null)
    : { user_ids: ids, action: 'extend_plan', months };
  return (
    <BulkDialog
      {...rest}
      title={`Give or extend a plan for ${peopleCount(ids.length)}`}
      icon={CalendarPlus}
      intro="A plan given here is a gift: no payment amount is recorded. Each person is written to the Activity log."
      body={body}
      confirmLabel={give ? `Give ${planName} to ${peopleCount(ids.length)}` : `Extend for ${peopleCount(ids.length)}`}
      dirty={until !== '' || months !== 1}
    >
      <Segmented label="What to do" options={PLAN_MODES} value={mode} onChange={setMode} />
      {give ? (
        <>
          <div className="flex flex-col gap-1.5">
            <span className="text-xs font-bold text-body">Plan</span>
            <Segmented label="Plan" options={PLAN_CHOICES} value={plan} onChange={setPlan} />
          </div>
          <TextField label="Plan ends on" type="date" value={until} min={min} onChange={(e) => setUntil(e.target.value)}
            error={until !== '' && !validUntil ? 'Pick a day after today.' : undefined}
            hint="It runs to the end of that day, Yangon time." />
          <p className="m-0 text-[13px] text-muted leading-normal">
            People already on a higher paid plan, a paid plan with no end date, or a paid plan that runs past this gift's end are skipped and listed. Free people, and trials that end sooner, get the gift.
          </p>
        </>
      ) : (
        <>
          <SelectField label="Add" value={months} onChange={(e) => setMonths(Number(e.target.value))}>
            {MONTHS.map((n) => <option key={n} value={n}>{n === 1 ? '1 month' : `${n} months`}</option>)}
          </SelectField>
          <p className="m-0 text-[13px] text-muted leading-normal">
            Each person's paid plan ends that many months later than it does now. People on a trial or Free are skipped,
            and so is a plan with no end date.
          </p>
        </>
      )}
    </BulkDialog>
  );
};

const TagDialog = ({ ids, tags, ...rest }) => {
  const [mode, setMode] = useState('add');
  const [tagId, setTagId] = useState('');
  const add = mode === 'add';
  const tag = tags.find((t) => t.id === tagId);
  const body = tag ? { user_ids: ids, action: add ? 'add_tag' : 'remove_tag', tag_id: tag.id } : null;
  return (
    <BulkDialog
      {...rest}
      title={`Tag ${peopleCount(ids.length)}`}
      icon={TagIcon}
      intro={add ? 'The tag goes on every ticked person. Anyone who has it already is left as they are.'
        : 'The tag comes off every ticked person who has it.'}
      body={body}
      confirmLabel={tag ? (add ? `Add “${tag.name}” to ${peopleCount(ids.length)}` : `Remove “${tag.name}” from ${peopleCount(ids.length)}`) : (add ? 'Add tag' : 'Remove tag')}
      dirty={tagId !== ''}
    >
      <Segmented label="Add or remove" options={TAG_MODES} value={mode} onChange={setMode} />
      {tags.length === 0 ? (
        <p className="m-0 text-[13px] text-muted">There are no tags yet. Make one from a person's page, with "Add tag".</p>
      ) : (
        <SelectField label="Tag" value={tagId} onChange={(e) => setTagId(e.target.value)}>
          <option value="">Choose a tag</option>
          {tags.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
        </SelectField>
      )}
    </BulkDialog>
  );
};

/**
 * The bar over the list while people are ticked: "N selected", Message, Give or extend plan, Tag, Clear. On a phone it
 * floats at the bottom of the screen; on wide screens it sits at the top of the list. `ids` are the ticked people
 * that are on screen; `names` maps an id to the name shown in the list; `onFinished({ done, failed })` runs after each
 * action so the page can untick `done` and reload. Write roles only.
 */
const BulkBar = ({ token, ids, names, tags, onClear, onFinished }) => {
  const [dialog, setDialog] = useState(null);   // 'message' | 'plan' | 'tag'
  const close = () => setDialog(null);
  const common = { token, ids, names, onClose: close, onFinished };
  return (
    <>
      <div
        role="toolbar"
        aria-label="Bulk actions"
        className={cx(
          'fixed z-30 left-3 right-3 bottom-3 rounded-2xl border border-line shadow-[0_10px_30px_rgba(16,24,21,0.25)]',
          'md:static md:z-auto md:rounded-none md:border-0 md:border-b md:shadow-none',
          'flex flex-wrap items-center gap-2 px-4 py-2.5 bg-jade-container',
        )}
      >
        <b className="text-sm text-jade-deep">{selectedText(ids.length)}</b>
        <span className="flex-1" />
        <Button size="sm" icon={Mail} onClick={() => setDialog('message')}>Message</Button>
        <Button size="sm" icon={CalendarPlus} onClick={() => setDialog('plan')}>Give or extend plan</Button>
        <Button size="sm" icon={TagIcon} onClick={() => setDialog('tag')}>Tag</Button>
        <button
          type="button"
          onClick={onClear}
          className="h-8 px-2 border-0 bg-transparent text-jade text-[13px] font-bold cursor-pointer rounded focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-jade"
        >
          Clear
        </button>
      </div>
      {dialog === 'message' && <MessageDialog {...common} />}
      {dialog === 'plan' && <PlanDialog {...common} />}
      {dialog === 'tag' && <TagDialog {...common} tags={tags} />}
    </>
  );
};

export default BulkBar;

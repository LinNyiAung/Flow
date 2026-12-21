import { useEffect, useState } from 'react';
import { Ban, Mail, Send, Trash2 } from 'lucide-react';
import {
  deleteUser, suspendUser, unsuspendUser, signOutUser, updateUserProfile, changeUserEmail,
  sendUserResetCode, messageUser, getCurrencies, errorMessage, ApiError,
} from './api';
import { useConfirm, useNotify } from './ui';
import ActionModal from './ActionModal';
import { useDiscardClose } from './useDiscardClose';
import { deletedToast, REASON_MAX, sameEmail } from './deletedShared';
import { actionErrorMessage } from './refusals';
import { fmtWhen } from './yangonTime';
import { Segmented, TextArea, TextField } from './kit';

const EMAIL_REMINDER = 'Only do this after checking who you are talking to (recent entries, budget names, their plan).';
const MESSAGE_TYPES = [
  { value: 'system_broadcast', label: 'System message' },
  { value: 'admin_announcement', label: 'Announcement' },
];
const RESET_REASONS = {
  recent: 'a code was sent a moment ago',
  hourly_limit: 'too many codes were sent in the last hour',
  locked: 'the account is locked after wrong codes',
  suspended: 'the account is suspended',
};

/**
 * Everything an admin can do to one person except the plan: suspend/unsuspend, sign out, reset code, message, edit
 * name and currency, correct the email, delete. Returns the handlers for the page's buttons, the profile draft and
 * `modals` (render it once). `onChanged` re-reads the person (rejects when that fails); `onDeleted` runs after a delete.
 */
export default function useUserActions({ token, user, onChanged, onDeleted }) {
  const who = `${user.name || 'This person'} (${user.email})`;
  const firstName = user.name || user.email;
  const suspension = user.suspension || null;

  const askConfirm = useConfirm();
  const notify = useNotify();
  const [active, setActive] = useState(null); // 'suspend' | 'message' | 'email' | 'delete'
  const [reason, setReason] = useState('');
  const [name, setName] = useState(user.name || '');
  const [currency, setCurrency] = useState(user.default_currency || 'usd');
  const [currencyList, setCurrencyList] = useState([]);
  const [currencyLoadFailed, setCurrencyLoadFailed] = useState(false);
  const [newEmail, setNewEmail] = useState('');
  const [msgTitle, setMsgTitle] = useState('');
  const [msgBody, setMsgBody] = useState('');
  const [msgType, setMsgType] = useState('system_broadcast');
  const [typedEmail, setTypedEmail] = useState('');
  const [deleteReason, setDeleteReason] = useState('');

  useEffect(() => {
    let alive = true;
    getCurrencies().then((r) => { if (alive) setCurrencyList(r.items || []); }).catch(() => { if (alive) setCurrencyLoadFailed(true); }); // the picker keeps the current one
    return () => { alive = false; };
  }, []);

  // The active currencies; the person's current one stays listed even when it is switched off.
  const currentCode = user.default_currency || 'usd';
  const currencyOptions = currencyList.filter((c) => c.active || c.code === currentCode);
  if (!currencyOptions.some((c) => c.code === currentCode)) currencyOptions.unshift({ code: currentCode, name: '' });

  const close = () => setActive(null);

  // After a success: the notice, the drafts cleared, the person re-read.
  const afterSuccess = async (text, after) => {
    notify('success', text);
    if (after) after();
    try {
      await onChanged();
    } catch {
      notify('error', 'Done, but the details could not be refreshed. Go back to the list and open this person again.');
    }
  };

  // Asks first (a plain confirm box), then runs the action (the box shows the wait and any error). `c.run` returns
  // the success text; `c.after` clears drafts on success.
  const ask = async (c) => {
    let text = '';
    const ok = await askConfirm({
      title: c.title,
      message: c.message,
      confirmLabel: c.confirmLabel,
      tone: c.tone,
      run: async () => {
        try {
          text = await c.run();
        } catch (err) {
          if (err instanceof ApiError && err.status === 409) { // the state moved on: show it
            try { await onChanged(); } catch { /* the error notice stays */ }
          }
          throw err;
        }
      },
    });
    if (!ok) return;
    await afterSuccess(text, c.after);
  };

  // The same for a pop-up with a form: runs at once (the pop-up is the question), closes on success.
  const submitModal = async (c) => {
    let text;
    try {
      text = await c.run();
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) { // the state moved on: show it and close
        try { await onChanged(); } catch { /* the error notice stays */ }
        close();
        notify('error', errorMessage(err, 'Something went wrong'));
        return;
      }
      throw err;
    }
    close();
    await afterSuccess(text, c.after);
  };

  const doSuspend = () => submitModal({
    run: async () => { await suspendUser(token, user.id, reason.trim()); return 'Suspended.'; },
    after: () => setReason(''),
  });

  const doUnsuspend = () => ask({
    title: 'Unsuspend this person?',
    message: `${who} will be able to sign in again.`,
    confirmLabel: 'Unsuspend',
    tone: 'warning',
    run: async () => { await unsuspendUser(token, user.id); return 'Unsuspended.'; },
  });

  const doSignOut = () => ask({
    title: 'Sign out everywhere?',
    message: `${who} is signed out on every device and must sign in again.`,
    confirmLabel: 'Sign out everywhere',
    tone: 'warning',
    run: async () => {
      const r = await signOutUser(token, user.id);
      return `Signed out (${r?.devices_removed ?? 0} ${r?.devices_removed === 1 ? 'device' : 'devices'} removed).`;
    },
  });

  const trimmedName = name.trim();
  const profileBody = {};
  if (trimmedName !== (user.name || '')) profileBody.name = trimmedName;
  if (currency !== (user.default_currency || 'usd')) profileBody.default_currency = currency;
  const profileChanged = Object.keys(profileBody).length > 0;
  const nameInvalid = profileBody.name !== undefined && trimmedName.length < 2;

  const doProfile = () => ask({
    title: 'Change this profile?',
    message: `${who}: ${[
      profileBody.name !== undefined && `name to "${profileBody.name}"`,
      profileBody.default_currency && `default currency to ${profileBody.default_currency.toUpperCase()}`,
    ].filter(Boolean).join(' and ')}.`,
    confirmLabel: 'Save changes',
    tone: 'warning',
    run: async () => { await updateUserProfile(token, user.id, profileBody); return 'Profile updated.'; },
  });

  const doResetCode = () => ask({
    title: 'Send a reset code?',
    message: `A password reset code goes by email to ${who}. You never see the code.`,
    confirmLabel: 'Send code',
    tone: 'warning',
    run: async () => {
      try {
        await sendUserResetCode(token, user.id);
      } catch (err) {
        const d = err instanceof ApiError && err.detail && typeof err.detail === 'object' ? err.detail : null;
        if (d && d.code === 'reset_code_not_sent') {
          const why = RESET_REASONS[d.reason] || d.message || 'it was not allowed right now';
          throw new Error(`Not sent: ${why}.${d.retry_at ? ` Try again after ${fmtWhen(d.retry_at)}.` : ''}`);
        }
        throw err;
      }
      return 'Sent.';
    },
  });

  const doMessage = () => submitModal({
    run: async () => {
      const r = await messageUser(token, user.id, {
        title: msgTitle.trim(), message: msgBody.trim(), notification_type: msgType,
      });
      const n = r?.devices ?? 0;
      return n === 0
        ? 'Message saved in the app; they have no device for a push right now.'
        : `Message saved in the app; push sent to ${n} ${n === 1 ? 'device' : 'devices'}.`;
    },
    after: () => { setMsgTitle(''); setMsgBody(''); },
  });

  const emailValue = newEmail.trim();
  const doEmail = () => submitModal({
    run: async () => { await changeUserEmail(token, user.id, emailValue); return 'Sign-in email changed.'; },
    after: () => setNewEmail(''),
  });

  // The delete pop-up has a reason and a typed email: closing it with either filled in asks first.
  const deleteDirty = active === 'delete' && (deleteReason.trim() !== '' || typedEmail.trim() !== '');
  const requestCloseDelete = useDiscardClose(deleteDirty, close, 'You have typed a reason or an email, and nobody is deleted yet.');

  const doDelete = async () => {
    let result;
    try {
      result = await deleteUser(token, user.id, deleteReason);
    } catch (err) {
      throw new Error(actionErrorMessage(err, 'Failed to delete user')); // a known refusal in plain English
    }
    close();
    notify('success', deletedToast(user.email, result?.removed_on));
    onDeleted();
  };

  const modals = (
    <>
      {active === 'suspend' && (
        <ActionModal title={`Suspend ${firstName}?`} confirmLabel="Suspend" tone="danger" icon={Ban}
          canConfirm={!!reason.trim()} onConfirm={doSuspend} onClose={close}>
          <p className="m-0 break-words">{who} cannot sign in until you unsuspend them. They get no notices or AI work meanwhile.</p>
          <TextField label="Reason (required, shown to admins only)" value={reason} onChange={(e) => setReason(e.target.value)}
            maxLength={500} autoFocus placeholder="For example: spam sign-ups" />
        </ActionModal>
      )}

      {active === 'message' && (
        <ActionModal title={`Send ${firstName} a message`} confirmLabel="Send message" icon={Send}
          canConfirm={!!msgTitle.trim() && !!msgBody.trim()} onConfirm={doMessage} onClose={close}>
          <p className="m-0 break-words">{who} gets it in the app and as a notification on their devices.</p>
          <div className="flex flex-col gap-1.5">
            <span className="text-xs font-bold text-body">Kind</span>
            <Segmented label="Message type" options={MESSAGE_TYPES} value={msgType} onChange={setMsgType} />
          </div>
          <TextField label="Title" value={msgTitle} onChange={(e) => setMsgTitle(e.target.value)} maxLength={100} autoFocus />
          <TextArea label="Message" value={msgBody} onChange={(e) => setMsgBody(e.target.value)} maxLength={500} rows={3}
            hint={`${msgBody.length} of 500 characters`} />
        </ActionModal>
      )}

      {active === 'email' && (
        <ActionModal title={`Change ${firstName}'s email`} confirmLabel="Change email" tone="danger" icon={Mail}
          canConfirm={!!emailValue} onConfirm={doEmail} onClose={close}>
          <p className="m-0 break-words">{who} will sign in with the new email from now on.</p>
          <div className="text-xs text-gold break-words">{EMAIL_REMINDER}</div>
          <TextField label="Current email" value={user.email} readOnly disabled />
          <TextField label="New email" type="email" value={newEmail} onChange={(e) => setNewEmail(e.target.value)}
            autoFocus placeholder="New email address" />
        </ActionModal>
      )}

      {active === 'delete' && (
        <ActionModal title={`Delete ${firstName}?`} confirmLabel="Delete account" tone="danger" icon={Trash2}
          errorText="Failed to delete user" canConfirm={sameEmail(typedEmail, user.email)} onConfirm={doDelete} onClose={requestCloseDelete}>
          <p className="m-0 break-words">
            They are signed out on every phone and hidden right away. For 30 days you can restore their account from
            Users &rsaquo; Recently deleted. After that their own book, with its entries and goals, is removed for good.
            Entries they added to a family book stay in that family, shown as a former member, unless no one
            else in it has an account: then that family book is removed too. Their family keeps them as a member until then.
          </p>
          <TextArea label="Reason (optional)" value={deleteReason} onChange={(e) => setDeleteReason(e.target.value)}
            maxLength={REASON_MAX} rows={2} hint={`${deleteReason.length} of ${REASON_MAX} characters. Only admins see it.`} />
          <TextField label="Type their email to confirm" value={typedEmail} onChange={(e) => setTypedEmail(e.target.value)}
            autoFocus autoComplete="off" hint={user.email} />
        </ActionModal>
      )}
    </>
  );

  return {
    suspension,
    openSuspend: () => { setReason(''); setActive('suspend'); },
    openMessage: () => setActive('message'),
    openEmail: () => setActive('email'),
    openDelete: () => { setTypedEmail(''); setDeleteReason(''); setActive('delete'); },
    doUnsuspend,
    doSignOut,
    doResetCode,
    profile: {
      name, setName, currency, setCurrency, currencyOptions, currencyLoadFailed, changed: profileChanged, nameInvalid, save: doProfile,
    },
    modals,
  };
}

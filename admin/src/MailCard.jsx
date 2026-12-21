import { useRef, useState } from 'react';
import { Mail } from 'lucide-react';
import { sendTestEmail } from './api';
import { actionErrorMessage } from './refusals';
import { fmtWhen } from './yangonTime';
import { mailCountsText, mailServerText, passwordText, usingGmailValues } from './healthShared';
import { Button, Card, NoteBar } from './kit';

/** One "label  value" line of the settings. */
const Line = ({ label, children }) => (
  <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-0.5 py-2.5 border-b border-line-soft last:border-b-0">
    <dt className="text-[13px] font-semibold text-muted">{label}</dt>
    <dd className="m-0 min-w-0 text-sm font-semibold text-ink break-all text-right">{children}</dd>
  </div>
);

/**
 * "Email sending" on Server health: where the server sends mail from (the settings the server was started with, never
 * the password), what went wrong with them, the counters since the server started, and "Send a test email to me".
 * `mail` is the `email` part of the health answer (or `GET /api/admin/mail`); `{ error }` when the server couldn't read it.
 */
const MailCard = ({ token, mail, onDone }) => {
  const [sending, setSending] = useState(false);
  const sendingRef = useRef(false);
  const [result, setResult] = useState(null);   // { ok, text }

  const sendTest = async () => {
    if (sendingRef.current) return;   // a second press while one is on its way does nothing
    sendingRef.current = true;
    setSending(true);
    setResult(null);
    try {
      const sent = await sendTestEmail(token);
      setResult({ ok: true, text: `Sent to ${sent?.to || 'you'}. Check its inbox.` });
    } catch (err) {
      const detail = err && typeof err === 'object' ? err.detail : null;
      const base = actionErrorMessage(err, 'Could not send the test email');
      const extra = detail && typeof detail === 'object' && detail.code === 'mail_failed' && detail.error ? ` (${detail.error})` : '';
      setResult({ ok: false, text: `${base}${extra}` });
    } finally {
      sendingRef.current = false;
      setSending(false);
      if (onDone) onDone();   // the page reads the counters again
    }
  };

  const unreadable = !mail || mail.error;
  const stats = mail?.stats || null;
  const warnings = Array.isArray(mail?.warnings) ? mail.warnings : [];

  return (
    <Card
      title="Email sending"
      subtitle="Verification and reset codes, reminders and test emails go out through this mail server."
      actions={
        <Button size="sm" icon={Mail} busy={sending} disabled={unreadable} onClick={sendTest}>Send a test email to me</Button>
      }
    >
      {unreadable ? (
        <NoteBar tone="gold">The mail settings could not be read right now. Reload to try again.</NoteBar>
      ) : (
        <>
          {usingGmailValues(mail) && <NoteBar>{"Today's Gmail values are used. Nothing is set for the mail server yet."}</NoteBar>}
          {warnings.map((w) => <NoteBar key={w} tone="gold">{w}</NoteBar>)}
          <dl className="m-0 flex flex-col">
            <Line label="Server">{mailServerText(mail)}</Line>
            <Line label="Login">{mail.username || 'None (no login)'}</Line>
            <Line label="From">{mail.from || 'Not set'}</Line>
            <Line label="Password">{passwordText(mail)}</Line>
            {stats && <Line label="Since the server started">{mailCountsText(stats)}</Line>}
            {stats?.last_success_at && <Line label="Last email sent">{fmtWhen(stats.last_success_at)}</Line>}
            {stats?.last_error && (
              <Line label="Last failure">
                {fmtWhen(stats.last_error.at)}{stats.last_error.error ? ` \u00b7 ${stats.last_error.error}` : ''}
              </Line>
            )}
          </dl>
        </>
      )}
      {result && (
        <div role="status" className={`text-sm font-semibold break-words ${result.ok ? 'text-jade' : 'text-red'}`}>{result.text}</div>
      )}
    </Card>
  );
};

export default MailCard;

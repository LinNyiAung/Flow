import { useState, useEffect } from 'react';
import { Send, Lock, AlertCircle } from 'lucide-react';
import { apiRequest, errorMessage, scheduleBroadcast } from './api';
import { useConfirm, useNotify } from './ui';
import { localInputToIso } from './appControlShared';
import { Button, Card, ErrorState, PageHeader, SelectField, Segmented, StatCard, TextArea, TextField, cx, hintClass, labelClass } from './kit';
import { fmtYangonDateTime } from './yangonTime';
import { BROADCAST_TARGETS, BROADCAST_TYPES, fmtNum } from './broadcastShared';
import BroadcastHistory from './BroadcastHistory';

const getBroadcastStats = (token) => apiRequest('/api/admin/broadcast-stats', { token });
const sendBroadcast = (token, data) =>
  apiRequest('/api/admin/broadcast-notification', { token, method: 'POST', body: data });

const MIN_AHEAD_MS = 60 * 1000;
const MAX_AHEAD_MS = 90 * 24 * 60 * 60 * 1000;

const EMPTY_BROADCAST_FORM = { title: '', message: '', target_users: 'all', notification_type: 'system_broadcast' };

const STAT_CARDS = [
  { label: 'Total Users', key: 'total_users', pushKey: 'users_with_push_enabled' },
  { label: 'Free Users', key: 'free_users', pushKey: 'free_with_push' },
  { label: 'Plus Users', key: 'plus_users', pushKey: 'plus_with_push' },
  { label: 'Pro Users', key: 'pro_users', pushKey: 'pro_with_push' },
  { label: 'Paid Users', key: 'paid_users', pushKey: 'paid_with_push' },
];


/** The first reason the form can't be sent yet, or null when it can. */
const formProblem = (form) => {
  if (!form.title.trim() && !form.message.trim()) return 'Fill in a title and a message';
  if (!form.title.trim()) return 'Fill in a title';
  if (!form.message.trim()) return 'Fill in a message';
  return null;
};

/** Why a "Send later" time can't be used yet, or null when it can. `text` is the datetime-local value. */
const whenProblem = (text) => {
  if (!text) return 'Pick a date and time';
  const ahead = new Date(text).getTime() - Date.now();
  if (Number.isNaN(ahead)) return 'Pick a date and time';
  if (ahead < MIN_AHEAD_MS) return 'Pick a time at least a minute from now';
  if (ahead > MAX_AHEAD_MS) return 'Pick a time up to 90 days ahead';
  return null;
};

/** A neutral phone-notification look. Title and message are plain text, never HTML. */
const NotificationPreview = ({ title, message }) => (
  <div className="mt-4 w-full max-w-full min-w-0 overflow-hidden rounded-2xl bg-track text-ink p-3">
    <div className="flex items-center gap-2 mb-1.5 min-w-0">
      <div className="w-5 h-5 rounded-md bg-jade-fill flex-shrink-0" />
      <span className="text-xs font-bold text-body">Toe Pwar</span>
      <span className="text-xs text-muted">&middot; now</span>
    </div>
    <div className="text-sm font-bold truncate min-w-0">{title}</div>
    <div className="text-sm text-body line-clamp-3 whitespace-pre-line break-words">{message}</div>
  </div>
);

const Broadcast = ({ token, writable }) => {
  const [refreshKey, setRefreshKey] = useState(0);
  const [statsState, setStatsState] = useState({ key: null, data: null, error: null });
  const [form, setForm] = useState(EMPTY_BROADCAST_FORM);
  const [touched, setTouched] = useState(false); // the admin has typed in the form or tried to send
  const [when, setWhen] = useState('now'); // 'now' or 'later'
  const [sendAt, setSendAt] = useState(''); // a datetime-local value, in the browser's time zone
  const [tried, setTried] = useState(false); // the admin pressed the send button
  const [sending, setSending] = useState(false);
  const [preparing, setPreparing] = useState(false); // counting the audience before the confirm opens
  const askConfirm = useConfirm();
  const notify = useNotify();

  const loading = statsState.key !== refreshKey;
  const stats = statsState.data;

  useEffect(() => {
    let cancelled = false;
    getBroadcastStats(token)
      .then((data) => {
        if (cancelled) return;
        setStatsState({ key: refreshKey, data, error: null });
      })
      .catch((err) => {
        if (cancelled) return;
        console.error('Error loading data:', err);
        setStatsState((prev) => ({ key: refreshKey, data: prev.data, error: errorMessage(err, 'Failed to load data') }));
      });
    return () => { cancelled = true; };
  }, [token, refreshKey]);

  const reload = () => setRefreshKey((k) => k + 1);

  const editForm = (patch) => {
    setForm((f) => ({ ...f, ...patch }));
    setTouched(true);
  };

  const problem = formProblem(form);
  const target = BROADCAST_TARGETS.find((t) => t.value === form.target_users);

  const handleSend = async () => {
    const later = when === 'later';
    if (problem || (later && whenProblem(sendAt))) { setTouched(true); setTried(true); return; }
    if (!target) return;
    const title = form.title.trim();
    const message = form.message.trim();
    const sendAtIso = later ? localInputToIso(sendAt) : null;
    const whenText = later ? fmtYangonDateTime(sendAtIso) : '';

    // Count the audience afresh, so the confirm shows today's reach, not the page's age.
    let fresh = null;
    setPreparing(true);
    try { fresh = await getBroadcastStats(token); } catch { fresh = null; } finally { setPreparing(false); }

    const audience = target.sentence.replace(/^all /, '');
    const reach = fresh && later ? (
      <p>
        It goes to whoever is in {target.sentence} then. Right now that&apos;s <strong>{fmtNum(fresh[target.statKey])}</strong> people
        ({fmtNum(fresh[target.pushKey])} with a device for a push).
      </p>
    ) : fresh ? (
      <p>
        Send to <strong>{fmtNum(fresh[target.statKey])}</strong> {audience}?{' '}
        {fmtNum(fresh[target.pushKey])} of them have a device for a push; everyone sees it in the app.
      </p>
    ) : (
      <p>Couldn&apos;t load how many people this reaches.</p>
    );

    let result = null;
    const done = await askConfirm({
      title: later ? `Schedule for ${whenText} (Yangon)?` : `Send to ${target.label}?`,
      message: (
        <div>
          {reach}
          <NotificationPreview title={title} message={message} />
        </div>
      ),
      confirmLabel: later ? 'Schedule' : 'Send',
      tone: 'warning',
      errorText: later ? 'Failed to schedule the broadcast' : 'Failed to send the broadcast',
      run: async () => {
        setSending(true);
        try {
          const body = {
            title,
            message,
            target_users: form.target_users,
            notification_type: form.notification_type || EMPTY_BROADCAST_FORM.notification_type,
          };
          result = later
            ? await scheduleBroadcast(token, { ...body, send_at: sendAtIso })
            : await sendBroadcast(token, body);
        } finally {
          setSending(false);
        }
      },
    });
    if (done && result) {
      notify('success', later
        ? `Scheduled for ${whenText} (Yangon).`
        : `Sent to ${fmtNum(result.total_users)} people: ${fmtNum(result.notifications_sent)} in-app notices, ${fmtNum(result.fcm_sent)} pushes (${fmtNum(result.fcm_failed)} failed).`);
      setForm(EMPTY_BROADCAST_FORM);
      setWhen('now');
      setSendAt('');
      setTouched(false);
      setTried(false);
      reload();
    }
  };

  const cannotSend = sending || preparing || !!problem;

  const choice = (on) => cx(
    'flex flex-col items-start gap-0.5 min-w-0 px-3 py-2.5 rounded-xl text-left cursor-pointer transition-colors',
    'focus-visible:outline focus-visible:outline-2 focus-visible:outline-jade',
    on ? 'border-[1.5px] border-jade bg-jade-container' : 'border border-outline bg-card hover:bg-hover',
  );
  const whenError = (sendAt || tried) ? whenProblem(sendAt) : null;

  return (
    <div className="animate-slideIn flex flex-col gap-6 max-w-[1240px]">
      <PageHeader
        group="Messaging"
        title="Broadcast Notifications"
        description="Send notifications to all users or specific groups"
      />

      {statsState.error && !loading && (
        <ErrorState title="Couldn't load this" text={statsState.error} onRetry={reload} />
      )}

      {stats && (
        <div className="grid grid-cols-2 md:grid-cols-[repeat(auto-fit,minmax(170px,1fr))] gap-4">
          {STAT_CARDS.map((stat) => (
            <StatCard key={stat.label} label={stat.label} value={fmtNum(stats[stat.key])} note={`${fmtNum(stats[stat.pushKey])} with push`} />
          ))}
        </div>
      )}

      {!writable ? (
        <div className="flex items-start gap-3 px-4 py-3.5 rounded-[14px] bg-blue-container text-blue text-sm font-medium leading-normal">
          <Lock size={18} aria-hidden="true" className="mt-0.5 flex-shrink-0" />
          <div className="min-w-0 break-words">Sending broadcast notifications requires the Admin or Super Admin role. Moderators have read-only access.</div>
        </div>
      ) : (
        <Card title="Send Broadcast Notification">
          <div className="flex flex-col gap-5">
            <fieldset className="border-0 m-0 p-0 min-w-0 flex flex-col gap-2">
              <legend className={cx(labelClass, 'mb-2 p-0')}>Target Users</legend>
              <div className="grid grid-cols-[repeat(auto-fit,minmax(120px,1fr))] gap-2">
                {BROADCAST_TARGETS.map((option) => (
                  <button key={option.value} type="button" aria-pressed={form.target_users === option.value}
                    onClick={() => setForm({ ...form, target_users: option.value })}
                    className={choice(form.target_users === option.value)}>
                    <span className={cx('text-sm font-bold break-words', form.target_users === option.value ? 'text-jade' : 'text-ink')}>{option.label}</span>
                    <span className="text-xs font-semibold text-muted tabular-nums">{stats ? `${fmtNum(stats[option.statKey])} users` : '\u2013'}</span>
                  </button>
                ))}
              </div>
            </fieldset>

            <div className="flex flex-col gap-1.5">
              <span className={labelClass}>When</span>
              <div>
                <Segmented label="When" value={when} onChange={setWhen}
                  options={[{ value: 'now', label: 'Send now' }, { value: 'later', label: 'Send later' }]} />
              </div>
              {when === 'later' && (
                <div className="mt-1.5 max-w-[360px] flex flex-col gap-1.5">
                  <TextField type="datetime-local" aria-label="Send at" value={sendAt} onChange={(e) => setSendAt(e.target.value)} error={whenError || undefined} />
                  <div className={hintClass}>Your browser&apos;s time zone. The confirm shows the Yangon time.</div>
                </div>
              )}
            </div>

            <SelectField label="Notification Type" className="max-w-[360px]" value={form.notification_type}
              onChange={(e) => setForm({ ...form, notification_type: e.target.value })}>
              {BROADCAST_TYPES.map((t) => <option key={t.value} value={t.value}>{t.label}</option>)}
            </SelectField>

            <TextField label="Title" value={form.title} onChange={(e) => editForm({ title: e.target.value })}
              placeholder="Enter notification title..." maxLength={100} hint={`${form.title.length}/100 characters`} />

            <TextArea label="Message" value={form.message} onChange={(e) => editForm({ message: e.target.value })}
              placeholder="Enter notification message..." rows={6} maxLength={500} hint={`${form.message.length}/500 characters`} />

            {touched && problem && <p role="alert" className="m-0 text-sm text-red">{problem}</p>}

            <div className="flex flex-wrap justify-end">
              <Button variant="primary" onClick={handleSend} disabled={cannotSend} busy={sending || preparing} className="w-full sm:w-auto">
                {sending ? (when === 'later' ? 'Scheduling...' : 'Sending...')
                  : preparing ? 'Checking\u2026'
                    : <><Send size={16} aria-hidden="true" />{when === 'later' ? 'Schedule Broadcast' : 'Send Broadcast Notification'}</>}
              </Button>
            </div>

            <div className="flex items-start gap-3 px-4 py-3 rounded-xl bg-gold-container text-gold text-[13px] font-medium leading-normal">
              <AlertCircle size={18} aria-hidden="true" className="mt-0.5 flex-shrink-0" />
              <div className="min-w-0 break-words">
                <strong>Note:</strong> {when === 'later' ? "When it's due, this goes to" : 'This will send notifications to'} {target?.sentence ?? 'the selected users'}.
                Users who have disabled this notification type will not receive it.
              </div>
            </div>
          </div>
        </Card>
      )}

      <BroadcastHistory token={token} writable={writable} refreshKey={refreshKey} onChanged={reload} />
    </div>
  );
};

export default Broadcast;

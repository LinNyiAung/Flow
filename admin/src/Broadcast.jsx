import { useState, useEffect } from 'react';
import { Send, Info } from 'lucide-react';
import { apiRequest, errorMessage, scheduleBroadcast } from './api';
import { useConfirm, useNotify } from './ui';
import { localInputToIso } from './appControlShared';
import { Button, Card, ErrorState, PageHeader, ReloadButton, SelectField, Segmented, TextArea, TextField, cx, labelClass } from './kit';
import { fmtTime, fmtYangonDay, fmtYangonSchedule, fmtYangonWeekdayDay } from './yangonTime';
import { fmtCount } from './numbers';
import { BROADCAST_TARGETS, BROADCAST_TYPES } from './broadcastShared';
import BroadcastHistory from './BroadcastHistory';

const getBroadcastStats = (token) => apiRequest('/api/admin/broadcast-stats', { token });
const sendBroadcast = (token, data) =>
  apiRequest('/api/admin/broadcast-notification', { token, method: 'POST', body: data });

const MIN_AHEAD_MS = 60 * 1000;
const MAX_AHEAD_MS = 90 * 24 * 60 * 60 * 1000;
const TITLE_MAX = 100;
const MESSAGE_MAX = 500;

const EMPTY_BROADCAST_FORM = { title: '', message: '', target_users: 'all', notification_type: 'system_broadcast' };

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

/** "6:00" for the phone's clock: the Yangon time without AM / PM. */
const clockText = (value) => fmtTime(value).replace(/ ?[AP]M$/, '');

/** How the notification shows on a phone (Preview card). Title and message are plain text, never HTML. */
function PreviewCard({ title, message, later, sendAtIso, reach }) {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const timer = setInterval(() => setNow(new Date()), 30000);
    return () => clearInterval(timer);
  }, []);
  const shown = later ? (sendAtIso ? new Date(sendAtIso) : null) : now;   // scheduled: its time, or none until one is picked
  return (
    <Card title="Preview" subtitle="How it shows on a phone">
      <div className="flex flex-col gap-4 rounded-[20px] bg-track p-4 min-w-0">
        {shown && (
          <div className="text-center">
            <div className="text-[44px] leading-none font-extrabold tracking-[-1px] text-ink tabular-nums">{clockText(shown)}</div>
            <div className="mt-1.5 text-[13px] font-semibold text-body">{fmtYangonDay(shown)}</div>
          </div>
        )}
        <div className="flex items-start gap-2.5 rounded-2xl bg-card border border-line p-3 min-w-0">
          <span aria-hidden="true" className="mt-0.5 w-7 h-7 rounded-lg bg-jade-fill flex-shrink-0" />
          <div className="min-w-0 flex-1">
            <div className="flex items-center gap-1.5 text-xs">
              <span className="font-bold text-body">Toe Pwar</span>
              {!later && <span className="text-muted">now</span>}
            </div>
            <div className={cx('text-sm font-bold break-words', title ? 'text-ink' : 'text-muted')}>{title || 'Your title'}</div>
            <div className={cx('text-sm whitespace-pre-line break-words line-clamp-4', message ? 'text-body' : 'text-muted')}>{message || 'Your message'}</div>
          </div>
        </div>
      </div>
      <div className="flex items-start gap-2.5 text-[13px] leading-normal text-body">
        <Info size={16} aria-hidden="true" className="mt-0.5 flex-shrink-0 text-muted" />
        <div className="min-w-0 break-words">{reach}</div>
      </div>
    </Card>
  );
}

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
  const later = when === 'later';
  const sendAtIso = later ? localInputToIso(sendAt) : null;
  const sendAtValid = later && !!sendAtIso && !whenProblem(sendAt);

  const handleSend = async () => {
    if (problem || (later && whenProblem(sendAt))) { setTouched(true); setTried(true); return; }
    if (!target) return;
    const title = form.title.trim();
    const message = form.message.trim();
    const whenText = later ? fmtYangonSchedule(sendAtIso) : '';

    // Count the audience afresh, so the confirm shows today's reach, not the page's age.
    let fresh = null;
    setPreparing(true);
    try { fresh = await getBroadcastStats(token); } catch { fresh = null; } finally { setPreparing(false); }

    const people = fresh ? <b>{fmtCount(fresh[target.statKey])} people</b> : <b>{target.sentence}</b>;
    const quoted = <b>{'\u201C'}{title}{'\u201D'}</b>;
    const body = later ? (
      <p className="m-0">
        {quoted} goes to about {people} on <b>{fmtYangonWeekdayDay(sendAtIso)} at {fmtTime(sendAtIso)}, Yangon time</b>.
        You can cancel it until then. Who is in the group is worked out when it goes out. People who turned this notification type off will not receive it.
      </p>
    ) : (
      <p className="m-0">
        {quoted} goes to about {people} right now
        {fresh ? ` (${fmtCount(fresh[target.pushKey])} have a device for a push; everyone sees it in the app)` : ''}.
        People who turned this notification type off will not receive it. It can&apos;t be taken back once it is sent.
      </p>
    );

    let result = null;
    const done = await askConfirm({
      title: later ? `Schedule this for ${target.who}?` : `Send this to ${target.who}?`,
      message: body,
      confirmLabel: later ? 'Schedule' : 'Send',
      tone: 'warning',
      errorText: later ? 'Failed to schedule the broadcast' : 'Failed to send the broadcast',
      run: async () => {
        setSending(true);
        try {
          const payload = {
            title,
            message,
            target_users: form.target_users,
            notification_type: form.notification_type || EMPTY_BROADCAST_FORM.notification_type,
          };
          result = later
            ? await scheduleBroadcast(token, { ...payload, send_at: sendAtIso })
            : await sendBroadcast(token, payload);
        } finally {
          setSending(false);
        }
      },
    });
    if (done && result) {
      notify('success', later
        ? `Scheduled for ${whenText} (Yangon).`
        : `Sent to ${fmtCount(result.total_users)} people: ${fmtCount(result.notifications_sent)} in-app notices, ${fmtCount(result.fcm_sent)} pushes (${fmtCount(result.fcm_failed)} failed).`);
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

  // "That is 6:00 PM in Yangon." once there is a time; the day is added when Yangon is on another date.
  let yangonNote = '';
  if (sendAtIso) {
    const yangonDay = fmtYangonWeekdayDay(sendAtIso);
    const sameDay = Number(yangonDay.split(' ')[1]) === new Date(sendAt).getDate();
    yangonNote = ` That is ${sameDay ? '' : `${yangonDay}, `}${fmtTime(sendAtIso)} in Yangon.`;
  }

  const reach = (
    <>
      {stats && target ? (
        <>Reaches about <b>{fmtCount(stats[target.statKey])} people</b> ({fmtCount(stats[target.pushKey])} with a device for a push). </>
      ) : null}
      Users who have disabled this notification type will not receive it.
    </>
  );

  return (
    <div className="animate-slideIn flex flex-col gap-6 max-w-[1240px]">
      <PageHeader
        group="Messaging"
        title="Broadcast"
        description={writable
          ? 'Send a push notification to everyone or to one plan, now or at a set time.'
          : 'Who a broadcast can reach, and the notifications sent or scheduled.'}
        actions={<ReloadButton onClick={reload} loading={loading} />}
      />

      {statsState.error && !loading && (
        <ErrorState title={'Couldn\u2019t load this'} text={statsState.error} onRetry={reload} />
      )}

      {!writable && (
        <Card title="Audiences" subtitle="Who a broadcast can reach today.">
          <ul className="m-0 p-0 list-none flex flex-col divide-y divide-line">
            {BROADCAST_TARGETS.map((option) => (
              <li key={option.value} className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-0.5 py-2 first:pt-0 last:pb-0">
                <span className="text-sm font-bold text-ink break-words">{option.label}</span>
                <span className="text-[13px] font-semibold text-body tabular-nums">
                  {stats ? `${fmtCount(stats[option.statKey])} people \u00B7 ${fmtCount(stats[option.pushKey])} with push` : '\u2013'}
                </span>
              </li>
            ))}
          </ul>
        </Card>
      )}

      {writable && (
        <div className="grid grid-cols-1 lg:grid-cols-[minmax(0,1fr)_320px] gap-6 items-start">
          <Card title="New notification" subtitle="Goes to the people in the group you pick who have notifications on.">
            <div className="flex flex-col gap-5">
              <fieldset className="border-0 m-0 p-0 min-w-0 flex flex-col gap-2">
                <legend className={cx(labelClass, 'mb-2 p-0')}>Send to</legend>
                <div className="grid grid-cols-[repeat(auto-fit,minmax(120px,1fr))] gap-2">
                  {BROADCAST_TARGETS.map((option) => (
                    <button key={option.value} type="button" aria-pressed={form.target_users === option.value}
                      onClick={() => setForm({ ...form, target_users: option.value })}
                      className={choice(form.target_users === option.value)}>
                      <span className={cx('text-sm font-bold break-words', form.target_users === option.value ? 'text-jade' : 'text-ink')}>{option.label}</span>
                      <span className="text-xs font-semibold text-muted tabular-nums">{stats ? `${fmtCount(stats[option.statKey])} people` : '\u2013'}</span>
                    </button>
                  ))}
                </div>
              </fieldset>

              <div className="flex flex-wrap items-start gap-x-5 gap-y-4">
                <SelectField label="Kind" className="w-full sm:w-[240px]" value={form.notification_type}
                  onChange={(e) => setForm({ ...form, notification_type: e.target.value })}>
                  {BROADCAST_TYPES.map((t) => <option key={t.value} value={t.value}>{t.label}</option>)}
                </SelectField>
                <div className="flex flex-col gap-1.5">
                  <span className={labelClass}>When</span>
                  <div>
                    <Segmented label="When" value={when} onChange={setWhen}
                      options={[{ value: 'now', label: 'Send now' }, { value: 'later', label: 'Send later' }]} />
                  </div>
                </div>
              </div>

              {later && (
                <div className="max-w-[360px]">
                  <TextField label="Send at" type="datetime-local" value={sendAt} onChange={(e) => setSendAt(e.target.value)}
                    error={whenError || undefined} hint={`Your browser\u2019s time.${yangonNote}`} />
                </div>
              )}

              <TextField label="Title" value={form.title} onChange={(e) => editForm({ title: e.target.value })}
                maxLength={TITLE_MAX} hint={`${form.title.length} of ${TITLE_MAX} characters`} />

              <TextArea label="Message" value={form.message} onChange={(e) => editForm({ message: e.target.value })}
                rows={6} maxLength={MESSAGE_MAX} hint={`${form.message.length} of ${MESSAGE_MAX} characters`} />

              {touched && problem && <p role="alert" className="m-0 text-sm text-red">{problem}</p>}

              <div className="flex flex-wrap justify-end">
                <Button variant="primary" onClick={handleSend} disabled={cannotSend} busy={sending || preparing} className="w-full sm:w-auto">
                  {sending ? (later ? 'Scheduling...' : 'Sending...')
                    : preparing ? 'Checking\u2026'
                      : <><Send size={16} aria-hidden="true" />{later ? (sendAtValid ? `Schedule for ${fmtTime(sendAtIso)}` : 'Schedule') : 'Send now'}</>}
                </Button>
              </div>
            </div>
          </Card>

          <PreviewCard title={form.title.trim()} message={form.message.trim()} later={later} sendAtIso={sendAtValid ? sendAtIso : null} reach={reach} />
        </div>
      )}

      <BroadcastHistory token={token} writable={writable} refreshKey={refreshKey} onChanged={reload} />
    </div>
  );
};

export default Broadcast;

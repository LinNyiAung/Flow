import { useState, useEffect, useRef } from 'react';
import { Send, Info } from 'lucide-react';
import {
  ApiError, apiRequest, cancelBroadcast, errorMessage, getGroupCount, getGroups, scheduleBroadcast, sendBroadcastHeld,
  sendTestBroadcast,
} from './api';
import { useConfirm, useNotify } from './ui';
import { localInputToIso } from './appControlShared';
import { Button, Card, ErrorState, PageHeader, ReloadButton, SelectField, Segmented, TextArea, TextField, cx, labelClass } from './kit';
import { fmtTime, fmtYangonDay, fmtYangonWeekdayDay } from './yangonTime';
import { fmtCount } from './numbers';
import {
  BROADCAST_TARGETS, BROADCAST_TYPES, UNDO_HINT, groupReachText, holdText, scheduledToastText, testSentText, undoDeadline,
} from './broadcastShared';
import { secondsLeft } from './toastShared';
import BroadcastHistory from './BroadcastHistory';

const getBroadcastStats = (token) => apiRequest('/api/admin/broadcast-stats', { token });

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

// `initialGroupId` preselects a saved group once (from the Saved groups page); `onGroupRead` tells App it was read;
// `onOpenGroups` opens the Saved groups page.
const Broadcast = ({ token, writable, initialGroupId = null, onGroupRead, onOpenGroups }) => {
  const [refreshKey, setRefreshKey] = useState(0);
  const [groupId, setGroupId] = useState(() => (writable && initialGroupId) || '');   // '' = a plan button decides
  const [groupsState, setGroupsState] = useState({ items: [], error: null });
  const [groupCount, setGroupCount] = useState({ id: null, data: null, error: null });
  const [testing, setTesting] = useState(false);
  const [asking, setAsking] = useState(false);   // the confirm box is open
  const busyRef = useRef(false);      // one send, schedule or test at a time: the server has no idempotency key
  const timers = useRef([]);          // History reloads after a held send's window
  const readOnce = useRef(false);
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

  // The group handed over from Saved groups is read once; App then forgets it.
  useEffect(() => {
    if (readOnce.current) return;
    readOnce.current = true;
    if (initialGroupId && onGroupRead) onGroupRead();
  }, [initialGroupId, onGroupRead]);

  useEffect(() => () => { timers.current.forEach(clearTimeout); }, []);

  // The saved groups to pick from (writers only: moderators cannot broadcast).
  useEffect(() => {
    if (!writable) return undefined;
    const controller = new AbortController();
    getGroups(token, controller.signal)
      .then((res) => setGroupsState({ items: Array.isArray(res?.items) ? res.items : [], error: null }))
      .catch((err) => {
        if (err?.name === 'AbortError') return;
        setGroupsState({ items: [], error: errorMessage(err, 'Could not load the saved groups.') });
      });
    return () => controller.abort();
  }, [token, writable, refreshKey]);

  // Who the picked group reaches now. A group deleted since it was picked is dropped.
  useEffect(() => {
    if (!groupId) return undefined;
    const controller = new AbortController();
    getGroupCount(token, groupId, controller.signal)
      .then((data) => setGroupCount({ id: groupId, data, error: null }))
      .catch((err) => {
        if (err?.name === 'AbortError') return;
        if (err instanceof ApiError && err.status === 404) { setGroupId(''); notify('error', 'That saved group no longer exists.'); return; }
        setGroupCount({ id: groupId, data: null, error: errorMessage(err, 'Could not count the group.') });
      });
    return () => controller.abort();
  }, [token, groupId, refreshKey, notify]);

  const reload = () => setRefreshKey((k) => k + 1);
  const reloadLater = (ms) => { timers.current.push(setTimeout(reload, ms)); };

  const editForm = (patch) => {
    setForm((f) => ({ ...f, ...patch }));
    setTouched(true);
  };

  const problem = formProblem(form);
  const target = BROADCAST_TARGETS.find((t) => t.value === form.target_users);
  const later = when === 'later';
  const sendAtIso = later ? localInputToIso(sendAt) : null;
  const sendAtValid = later && !!sendAtIso && !whenProblem(sendAt);

  const group = groupId ? groupsState.items.find((g) => g.id === groupId) : null;
  const groupLabel = group ? `the saved group \u201C${group.name}\u201D` : null;   // a group not in the list yet reads as "the saved group"
  const whoText = groupId ? (groupLabel || 'the saved group') : target?.who;
  const countNow = groupId && groupCount.id === groupId ? groupCount.data : null;

  // Undo for a held send or a schedule: the button counts down to `until`; one press cancels the row, once.
  const offerUndo = (text, id, until, undoneText) => {
    let pressed = false;
    const undo = async () => {
      if (pressed) return;
      pressed = true;
      try {
        await cancelBroadcast(token, id);
        notify('success', undoneText);
      } catch (err) {
        // 409: the send had already started; 404: gone. Say so rather than claim nothing went out.
        notify('error', err instanceof ApiError && err.status === 409
          ? 'Too late to undo: it has already gone out or was cancelled.'
          : errorMessage(err, 'Could not undo the broadcast.'));
      }
      reload();
    };
    if (until - Date.now() > 1000) notify('success', text, { action: { label: 'Undo', onClick: undo }, until });
    else notify('success', text);
  };

  const handleSend = async () => {
    if (busyRef.current) return;
    if (problem || (later && whenProblem(sendAt))) { setTouched(true); setTried(true); return; }
    if (!target) return;
    busyRef.current = true;
    try {
      await sendFlow();
    } finally {
      busyRef.current = false;
      setAsking(false);
    }
  };

  const sendFlow = async () => {
    const title = form.title.trim();
    const message = form.message.trim();

    // Count the audience afresh, so the confirm shows today's reach, not the page's age.
    let reachNow = null;   // { people, push } or null when the count failed
    setPreparing(true);
    try {
      if (groupId) {
        const c = await getGroupCount(token, groupId);
        reachNow = { people: c.count, push: c.with_push };
      } else {
        const s = await getBroadcastStats(token);
        reachNow = { people: s[target.statKey], push: s[target.pushKey] };
      }
    } catch (err) {
      if (groupId && err instanceof ApiError && err.status === 404) {
        setGroupId('');
        notify('error', 'That saved group no longer exists. Pick another.');
        return;
      }
      reachNow = null;
    } finally {
      setPreparing(false);
    }

    const people = reachNow ? <b>{fmtCount(reachNow.people)} people</b> : <b>{groupId ? 'the people in the group' : target.sentence}</b>;
    const quoted = <b>{'\u201C'}{title}{'\u201D'}</b>;
    const body = later ? (
      <p className="m-0">
        {quoted} goes to about {people} on <b>{fmtYangonWeekdayDay(sendAtIso)} at {fmtTime(sendAtIso)}, Yangon time</b>.
        You can cancel it until then, and undo for 10 seconds after you schedule it.
        {groupId ? ' Who is in the group is worked out when it goes out, from the rules as they are now.' : ' Who is in the group is worked out when it goes out.'} People who turned this notification type off will not receive it.
      </p>
    ) : (
      <p className="m-0">
        {quoted} goes to about {people}
        {reachNow ? ` (${fmtCount(reachNow.push)} have a device for a push; everyone sees it in the app)` : ''}.
        You can undo for 10 seconds. People who turned this notification type off will not receive it.
      </p>
    );

    let result = null;
    let arrivedAt = 0;
    setAsking(true);
    const done = await askConfirm({
      title: later ? `Schedule this for ${whoText}?` : `Send this to ${whoText}?`,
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
            notification_type: form.notification_type || EMPTY_BROADCAST_FORM.notification_type,
            ...(groupId ? { group_id: groupId } : { target_users: form.target_users }),
          };
          result = later
            ? await scheduleBroadcast(token, { ...payload, send_at: sendAtIso })
            : await sendBroadcastHeld(token, payload);
          arrivedAt = Date.now();
        } finally {
          setSending(false);
        }
      },
    });
    if (done && result) {
      const until = undoDeadline(later ? null : result.undo_until, arrivedAt);
      if (later) {
        offerUndo(scheduledToastText(whoText, sendAtIso), result.id, until, 'Not scheduled. Nothing will go out.');
      } else {
        const audience = result.audience ?? reachNow?.people ?? 0;
        offerUndo(holdText(audience, Math.max(1, secondsLeft(until, arrivedAt))), result.id, until, 'Not sent. Nothing went out.');
        reloadLater(Math.max(0, until - Date.now()) + 3000);   // the History shows how it went once the hold is over
      }
      setForm(EMPTY_BROADCAST_FORM);
      setGroupId('');
      setWhen('now');
      setSendAt('');
      setTouched(false);
      setTried(false);
      reload();
    }
  };

  const handleTest = async () => {
    if (busyRef.current) return;
    if (problem) { setTouched(true); return; }
    busyRef.current = true;
    setTesting(true);
    try {
      const res = await sendTestBroadcast(token, {
        title: form.title.trim(),
        message: form.message.trim(),
        notification_type: form.notification_type || EMPTY_BROADCAST_FORM.notification_type,
      });
      notify('success', testSentText(res?.devices));
    } catch (err) {
      notify('error', errorMessage(err, 'Could not send the test.'));
    } finally {
      busyRef.current = false;
      setTesting(false);
    }
  };

  const cannotSend = sending || preparing || asking || testing || !!problem;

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
      {groupId ? (
        countNow ? <>Reaches about <b>{fmtCount(countNow.count)} people</b> ({fmtCount(countNow.with_push)} with a phone). </> : null
      ) : stats && target ? (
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
          ? 'Send a push notification to everyone, one plan or a saved group, now or at a set time.'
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
                  {BROADCAST_TARGETS.map((option) => {
                    const on = !groupId && form.target_users === option.value;
                    return (
                      <button key={option.value} type="button" aria-pressed={on}
                        onClick={() => { setForm({ ...form, target_users: option.value }); setGroupId(''); }}
                        className={choice(on)}>
                        <span className={cx('text-sm font-bold break-words', on ? 'text-jade' : 'text-ink')}>{option.label}</span>
                        <span className="text-xs font-semibold text-muted tabular-nums">{stats ? `${fmtCount(stats[option.statKey])} people` : '\u2013'}</span>
                      </button>
                    );
                  })}
                </div>
                <div className="flex flex-wrap items-end gap-x-3 gap-y-2 mt-2">
                  <SelectField label="Saved group" className="w-full sm:w-[320px]" value={groupId}
                    onChange={(e) => setGroupId(e.target.value)}
                    hint={groupsState.error || (groupId ? (countNow ? groupReachText(countNow) : groupCount.error || 'Counting\u2026') : undefined)}>
                    <option value="">Or pick a saved group{'\u2026'}</option>
                    {groupsState.items.map((g) => <option key={g.id} value={g.id}>{g.name}</option>)}
                  </SelectField>
                  {onOpenGroups && <Button size="sm" onClick={onOpenGroups}>Manage groups</Button>}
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

              <div className="flex flex-col gap-2">
                <div className="flex flex-wrap justify-end gap-2">
                  <Button variant="secondary" onClick={handleTest} disabled={cannotSend} busy={testing} className="w-full sm:w-auto">
                    {testing ? 'Sending test\u2026' : 'Send a test to me'}
                  </Button>
                  <Button variant="primary" onClick={handleSend} disabled={cannotSend} busy={sending || preparing} className="w-full sm:w-auto">
                    {sending ? (later ? 'Scheduling...' : 'Sending...')
                      : preparing ? 'Checking\u2026'
                        : <><Send size={16} aria-hidden="true" />{later ? (sendAtValid ? `Schedule for ${fmtTime(sendAtIso)}` : 'Schedule') : 'Send now'}</>}
                  </Button>
                </div>
                <p className="m-0 text-xs text-muted sm:text-right">{UNDO_HINT}</p>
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

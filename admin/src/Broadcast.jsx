import { useState, useEffect } from 'react';
import { Users, Send, Lock, RefreshCw, AlertCircle } from 'lucide-react';
import { apiRequest, errorMessage, scheduleBroadcast } from './api';
import { useConfirm, useNotify } from './ui';
import { field, localInputToIso } from './appControlShared';
import { fmtYangonDateTime } from './yangonTime';
import { BROADCAST_TARGETS } from './broadcastShared';
import BroadcastHistory from './BroadcastHistory';

const fmtNum = (v) => (Number(v) || 0).toLocaleString();

const getBroadcastStats = (token) => apiRequest('/api/admin/broadcast-stats', { token });
const sendBroadcast = (token, data) =>
  apiRequest('/api/admin/broadcast-notification', { token, method: 'POST', body: data });

const MIN_AHEAD_MS = 60 * 1000;
const MAX_AHEAD_MS = 90 * 24 * 60 * 60 * 1000;

const EMPTY_BROADCAST_FORM = { title: '', message: '', target_users: 'all', notification_type: 'system_broadcast' };

const STAT_CARDS = [
  { label: 'Total Users', key: 'total_users', pushKey: 'users_with_push_enabled', color: 'text-blue-500', bg: 'bg-blue-500/10' },
  { label: 'Free Users', key: 'free_users', pushKey: 'free_with_push', color: 'text-emerald-500', bg: 'bg-emerald-500/10' },
  { label: 'Plus Users', key: 'plus_users', pushKey: 'plus_with_push', color: 'text-amber-500', bg: 'bg-amber-500/10' },
  { label: 'Pro Users', key: 'pro_users', pushKey: 'pro_with_push', color: 'text-violet-400', bg: 'bg-violet-500/10' },
  { label: 'Paid Users', key: 'paid_users', pushKey: 'paid_with_push', color: 'text-orange-400', bg: 'bg-orange-500/10' },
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
  <div className="mt-4 w-full max-w-full min-w-0 overflow-hidden rounded-2xl bg-slate-100 text-slate-900 p-3 shadow-md">
    <div className="flex items-center gap-2 mb-1.5 min-w-0">
      <div className="w-5 h-5 rounded-md bg-gradient-to-br from-blue-500 to-violet-500 flex-shrink-0" />
      <span className="text-xs font-semibold text-slate-600">Toe Pwar</span>
      <span className="text-xs text-slate-500">· now</span>
    </div>
    <div className="text-sm font-bold truncate min-w-0">{title}</div>
    <div className="text-sm text-slate-700 line-clamp-3 whitespace-pre-line break-words">{message}</div>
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

  return (
    <div className="animate-slideIn">
      <div className="mb-6 md:mb-8 mt-2 md:mt-0">
        <h1 className="text-3xl md:text-4xl font-bold mb-2 bg-gradient-to-br from-slate-100 to-slate-400 bg-clip-text text-transparent">Broadcast Notifications</h1>
        <p className="text-slate-400 font-medium text-sm md:text-base">Send notifications to all users or specific groups</p>
      </div>

      {statsState.error && !loading && (
        <div className="mb-6 p-4 bg-red-500/5 border border-red-500/20 rounded-2xl flex flex-col md:flex-row md:items-center gap-3">
          <AlertCircle size={20} className="text-red-400 flex-shrink-0" />
          <div className="flex-1 text-sm text-red-300">{statsState.error}</div>
          <button onClick={reload} className="px-4 py-2 bg-red-500/15 border border-red-500/30 rounded-lg text-red-300 text-sm font-semibold hover:bg-red-500/25 transition-colors flex items-center gap-2 self-start md:self-auto">
            <RefreshCw size={14} /> Retry
          </button>
        </div>
      )}

      {stats && (
        <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-5 gap-4 md:gap-6 mb-8">
          {STAT_CARDS.map((stat) => (
            <div key={stat.label} className="bg-gradient-to-br from-slate-800/60 to-slate-700/30 p-5 md:p-7 rounded-2xl border border-white/5 shadow-xl">
              <div className={`w-12 h-12 md:w-14 md:h-14 ${stat.bg} rounded-2xl flex items-center justify-center mb-5`}>
                <Users size={24} className={`md:w-7 md:h-7 ${stat.color}`} strokeWidth={2} />
              </div>
              <div className="text-3xl md:text-4xl font-bold text-slate-100 mb-2">{fmtNum(stats[stat.key])}</div>
              <div className="text-sm text-slate-400 font-medium mb-1">{stat.label}</div>
              <div className="text-xs text-slate-500">{fmtNum(stats[stat.pushKey])} with push</div>
            </div>
          ))}
        </div>
      )}

      {!writable ? (
        <div className="bg-slate-500/10 border border-slate-500/30 rounded-2xl p-5 flex items-start gap-3">
          <Lock size={20} className="text-slate-400 mt-0.5 flex-shrink-0" />
          <div className="text-sm text-slate-300">Sending broadcast notifications requires the Admin or Super Admin role. Moderators have read-only access.</div>
        </div>
      ) : (
        <div className="bg-gradient-to-br from-slate-800/60 to-slate-700/30 rounded-2xl border border-white/5 p-6 md:p-8">
          <h2 className="text-xl md:text-2xl font-bold mb-6 text-slate-100">Send Broadcast Notification</h2>
          <div className="space-y-6">
            <div>
              <label className="block text-slate-300 text-sm font-semibold mb-3">Target Users</label>
              <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-5 gap-3 md:gap-4">
                {BROADCAST_TARGETS.map((option) => (
                  <button key={option.value} onClick={() => setForm({ ...form, target_users: option.value })}
                    className={`p-4 rounded-xl border-2 transition-all ${form.target_users === option.value ? 'border-blue-500 bg-blue-500/10 text-blue-400' : 'border-slate-600/30 bg-slate-800/50 text-slate-400 hover:border-slate-500/50'}`}>
                    <div className="text-lg font-bold mb-1">{option.label}</div>
                    <div className="text-sm opacity-70">{stats ? `${fmtNum(stats[option.statKey])} users` : '–'}</div>
                  </button>
                ))}
              </div>
            </div>
            <div>
              <label className="block text-slate-300 text-sm font-semibold mb-3">When</label>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 md:gap-4">
                {[{ value: 'now', label: 'Send now' }, { value: 'later', label: 'Send later' }].map((option) => (
                  <button key={option.value} type="button" onClick={() => setWhen(option.value)}
                    className={`p-4 rounded-xl border-2 transition-all text-lg font-bold ${when === option.value ? 'border-blue-500 bg-blue-500/10 text-blue-400' : 'border-slate-600/30 bg-slate-800/50 text-slate-400 hover:border-slate-500/50'}`}>
                    {option.label}
                  </button>
                ))}
              </div>
              {when === 'later' && (
                <div className="mt-3">
                  <input type="datetime-local" aria-label="Send at" value={sendAt}
                    onChange={(e) => setSendAt(e.target.value)}
                    className={field} />
                  {(sendAt || tried) && whenProblem(sendAt) && <p className="text-sm text-red-400 mt-2">{whenProblem(sendAt)}</p>}
                  <div className="text-xs text-slate-500 mt-2">Your browser&apos;s time zone. The confirm shows the Yangon time.</div>
                </div>
              )}
            </div>
            <div>
              <label className="block text-slate-300 text-sm font-semibold mb-3">Notification Type</label>
              <select value={form.notification_type} onChange={(e) => setForm({ ...form, notification_type: e.target.value })}
                className="w-full px-4 py-3.5 bg-slate-800/50 border border-slate-600/30 rounded-xl text-slate-100 text-[15px] outline-none cursor-pointer focus:border-blue-500">
                <option value="system_broadcast">System Broadcast</option>
                <option value="admin_announcement">Admin Announcement</option>
              </select>
            </div>
            <div>
              <label className="block text-slate-300 text-sm font-semibold mb-3">Title</label>
              <input type="text" value={form.title} onChange={(e) => editForm({ title: e.target.value })}
                placeholder="Enter notification title..." maxLength={100}
                className="w-full px-4 py-3.5 bg-slate-800/50 border border-slate-600/30 rounded-xl text-slate-100 text-[15px] outline-none transition-all focus:border-blue-500 focus:bg-slate-800/80" />
              <div className="text-xs text-slate-500 mt-2">{form.title.length}/100 characters</div>
            </div>
            <div>
              <label className="block text-slate-300 text-sm font-semibold mb-3">Message</label>
              <textarea value={form.message} onChange={(e) => editForm({ message: e.target.value })}
                placeholder="Enter notification message..." rows={6} maxLength={500}
                className="w-full px-4 py-3.5 bg-slate-800/50 border border-slate-600/30 rounded-xl text-slate-100 text-[15px] outline-none transition-all focus:border-blue-500 focus:bg-slate-800/80 resize-none" />
              <div className="text-xs text-slate-500 mt-2">{form.message.length}/500 characters</div>
            </div>
            {touched && problem && <p className="text-sm text-red-400">{problem}</p>}
            <button onClick={handleSend} disabled={cannotSend}
              className={`w-full py-4 rounded-xl text-white text-base font-semibold transition-all duration-300 shadow-lg flex items-center justify-center gap-3 ${cannotSend ? 'bg-slate-600 cursor-not-allowed' : 'bg-gradient-to-br from-blue-500 to-violet-500 hover:-translate-y-0.5 hover:shadow-blue-500/40 shadow-blue-500/30'}`}>
              {sending ? <><RefreshCw size={20} className="animate-spin" />{when === 'later' ? 'Scheduling...' : 'Sending...'}</> : preparing ? <><RefreshCw size={20} className="animate-spin" />Checking…</> : <><Send size={20} />{when === 'later' ? 'Schedule Broadcast' : 'Send Broadcast Notification'}</>}
            </button>
            <div className="bg-amber-500/10 border border-amber-500/30 rounded-xl p-4 flex items-start gap-3">
              <AlertCircle size={20} className="text-amber-500 mt-0.5 flex-shrink-0" />
              <div className="text-sm text-amber-300">
                <strong>Note:</strong> {when === 'later' ? "When it's due, this goes to" : 'This will send notifications to'} {target?.sentence ?? 'the selected users'}.
                Users who have disabled this notification type will not receive it.
              </div>
            </div>
          </div>
        </div>
      )}

      <BroadcastHistory token={token} writable={writable} refreshKey={refreshKey} onChanged={reload} />
    </div>
  );
};

export default Broadcast;

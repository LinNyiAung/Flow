// Pure helpers for the Alerts & summary page: the summary's time choices, the draft that "Save" compares with the
// server, who gets what, and the plain sentences for the test alert and the alert lines. Times are Yangon time.
import { dayKey, fmtTime, fmtWhen } from './yangonTime';
import { clockText } from './jobsShared';

const SWITCHES = ['on', 'telegram', 'email'];
const SUMMARY_SWITCHES = ['on', 'telegram', 'email'];

/** Every time the daily summary can go out: '00:00', '00:15' ... '23:45' (96 choices; the server takes 15-minute steps). */
export const summaryTimes = () => {
  const out = [];
  for (let h = 0; h < 24; h += 1) {
    for (let m = 0; m < 60; m += 15) out.push(`${String(h).padStart(2, '0')}:${String(m).padStart(2, '0')}`);
  }
  return out;
};

/** '08:30' -> '8:30 AM', '13:00' -> '1:00 PM', '00:15' -> '12:15 AM'; a dash for anything else. */
export const timeLabel = (hhmm) => clockText(hhmm);

/** The send times to offer: all 96, plus the stored one if it is somehow not among them. */
export const timeChoices = (current) => {
  const all = summaryTimes();
  return current && !all.includes(current) ? [...all, current].sort() : all;
};

const sortedIds = (list) => [...(Array.isArray(list) ? list : [])].sort();

/** What the page edits, copied from the server's answer: `{ rules: [{ id, on, telegram, email }], summary: { on, time, telegram, email, include } }`. */
export const alertDraft = (server) => ({
  rules: (Array.isArray(server?.rules) ? server.rules : []).map((r) => ({
    id: r.id, on: !!r.on, telegram: !!r.telegram, email: !!r.email,
  })),
  summary: {
    on: !!server?.summary?.on,
    time: server?.summary?.time || '08:30',
    telegram: !!server?.summary?.telegram,
    email: !!server?.summary?.email,
    include: Array.isArray(server?.summary?.include) ? [...server.summary.include] : [],
  },
});

/**
 * What a save must name: only the rules and summary fields that differ from the server's. `{}` when nothing differs.
 * `{ rules?: [{ id, ...changed switches }], summary?: { ...changed fields } }`; `include` is sent whole when it changed.
 */
export const alertPatch = (server, draft) => {
  const base = alertDraft(server);
  const patch = {};
  const rules = [];
  for (const d of draft?.rules || []) {
    const b = base.rules.find((r) => r.id === d.id);
    if (!b) continue;
    const diff = {};
    for (const k of SWITCHES) if (d[k] !== b[k]) diff[k] = d[k];
    if (Object.keys(diff).length) rules.push({ id: d.id, ...diff });
  }
  if (rules.length) patch.rules = rules;
  const s = draft?.summary;
  if (s) {
    const diff = {};
    for (const k of SUMMARY_SWITCHES) if (s[k] !== base.summary[k]) diff[k] = s[k];
    if (s.time !== base.summary.time) diff.time = s.time;
    if (sortedIds(s.include).join('|') !== sortedIds(base.summary.include).join('|')) diff.include = [...s.include];
    if (Object.keys(diff).length) patch.summary = diff;
  }
  return patch;
};

/** How many things the draft changes (each rule switch, each summary field and the include list count one). */
export const alertChangeCount = (server, draft) => {
  const patch = alertPatch(server, draft);
  const fromRules = (patch.rules || []).reduce((n, r) => n + Object.keys(r).length - 1, 0);
  return fromRules + Object.keys(patch.summary || {}).length;
};

/** True when the draft differs from the server's settings (shows the unsaved bar). */
export const alertChanges = (server, draft) => alertChangeCount(server, draft) > 0;

/** True when saving this patch turns "Money in" on for the summary (it sends revenue to Telegram, so the page asks first). */
export const addsMoneyIn = (server, patch) =>
  Array.isArray(patch?.summary?.include) && patch.summary.include.includes('money_in')
  && !(server?.summary?.include || []).includes('money_in');

const sameEmail = (a, b) => !!a && !!b && String(a).toLowerCase() === String(b).toLowerCase();
const personName = (p) => p?.name || p?.email || 'Someone';

/** Who gets email: 'Nobody yet', 'You', 'You and Su Myat', 'You and 2 others' (`myEmail` is the signed-in admin's). */
export const recipientsText = (list, myEmail) => {
  const people = Array.isArray(list) ? list : [];
  const others = people.filter((p) => !sameEmail(p?.email, myEmail));
  const me = people.length > others.length;
  if (!me && others.length === 0) return 'Nobody yet';
  if (me && others.length === 0) return 'You';
  if (me) return others.length === 1 ? `You and ${personName(others[0])}` : `You and ${others.length} others`;
  return others.length === 1 ? personName(others[0]) : `${others.length} people`;
};

const emailCount = (n) => (n === 1 ? '1 email' : `${n} emails`);

/**
 * The sentence under "Send a test alert". The server's own words for a Telegram failure are shown as they came,
 * e.g. 'Telegram failed (HTTPError (401)).'.
 */
export const testResultText = (res) => {
  const email = res?.email || null;
  const emailSent = email ? Number(email.sent) || 0 : 0;
  const emailFailed = email ? Number(email.failed) || 0 : 0;
  const telegram = res?.telegram;
  let text;
  if (telegram === 'sent') text = emailSent > 0 ? `Sent to Telegram and ${emailCount(emailSent)}.` : 'Sent to Telegram.';
  else if (telegram === 'off') text = emailSent > 0 ? `Telegram is off. Sent to ${emailCount(emailSent)}.` : 'Telegram is off.';
  else {
    const why = res?.telegram_error ? ` (${res.telegram_error})` : '';
    text = `Telegram failed${why}.${emailSent > 0 ? ` Sent to ${emailCount(emailSent)}.` : ''}`;
  }
  if (!email) text += ' Nobody gets email alerts yet.';
  else if (emailFailed > 0) text += ` ${emailCount(emailFailed)} could not be sent.`;
  return text;
};

/** How the test went: 'ok' (something went out, nothing failed), 'warn' (nothing went out, nothing failed), 'bad' (a channel failed). */
export const testResultTone = (res) => {
  const emailSent = Number(res?.email?.sent) || 0;
  const emailFailed = Number(res?.email?.failed) || 0;
  if (res?.telegram === 'failed' || emailFailed > 0) return 'bad';
  return res?.telegram === 'sent' || emailSent > 0 ? 'ok' : 'warn';
};

/** 'open' (still a problem), 'fixed' (it cleared) or 'sent' (a one-off message with nothing to fix). */
export const eventState = (e) => {
  if (e?.once) return 'sent';
  return e?.resolved_at ? 'fixed' : 'open';
};

const clockOf = (iso, now) => (dayKey(iso) === dayKey(now) ? fmtTime(iso) : fmtWhen(iso, now));

/** 'A background job failed · Downgrade expired plans · since 11:42 AM' / '... · fixed 12:10 PM' / '... · sent 9:00 AM'. */
export const eventLine = (e, now = new Date()) => {
  const state = eventState(e);
  const tail = state === 'fixed' ? `fixed ${clockOf(e.resolved_at, now)}`
    : state === 'sent' ? `sent ${clockOf(e.opened_at, now)}`
      : `since ${clockOf(e.opened_at, now)}`;
  const parts = [e?.title || e?.rule, e?.label, tail].filter(Boolean);
  return parts.join(' \u00b7 ');
};

/**
 * What to tell the owner about Telegram: `{ on, text, problem }`. `problem` is set when the last send since the server
 * started failed and nothing has gone out after it. It is the server's own words.
 */
export const telegramInfo = (tg) => {
  if (!tg || !tg.configured) {
    return {
      on: false,
      text: "Telegram is off. It is switched on in the server's settings by whoever runs the server, so there is nothing to enter here (TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID aren't set on the server).",
      problem: null,
    };
  }
  const err = tg.last_error;
  const failedAfter = err && (!tg.last_sent_at || new Date(err.at).getTime() > new Date(tg.last_sent_at).getTime());
  return {
    on: true,
    text: `On. Messages go to the chat set on the server (${tg.chat || 'chat not shown'}).`,
    problem: failedAfter ? `The last Telegram message could not be sent (${err.error || 'no reason given'}).` : null,
  };
};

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

/** True when these summary settings send "Money in" to Telegram (given Telegram is set up on the server). */
export const moneyToTelegram = (summary) =>
  !!summary?.on && !!summary?.telegram && Array.isArray(summary?.include) && summary.include.includes('money_in');

/**
 * True when saving `draft` starts sending "Money in" (revenue) to Telegram, which it didn't do before: Money in turned
 * on while the summary goes to Telegram, the summary's Telegram switch turned on while Money in is in, or the summary
 * itself turned on with both. Only while Telegram is set up (`telegramOn`); the page asks first (ruling R22).
 */
export const startsMoneyToTelegram = (server, draft, telegramOn) =>
  !!telegramOn && moneyToTelegram(draft?.summary) && !moneyToTelegram(alertDraft(server).summary);

/** The line under "Money in": where it goes. Telegram is switched on in the server's settings, out of this page's reach. */
export const moneyInNote = (telegramOn) => (telegramOn
  ? 'This also goes to the Telegram chat while "Send it to Telegram" is on.'
  : 'If Telegram is set up, this also goes to the Telegram chat.');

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

const KEY_HINT = 'Check the bot key and chat id on the server.';

/**
 * The server's reason for a failed Telegram send (a class name and maybe an HTTP status, e.g. 'HTTPError (401)') in
 * plain words; null when there is none.
 */
export const telegramErrorText = (error) => {
  if (!error) return null;
  const raw = String(error);
  const status = /\((\d{3})\)/.exec(raw);
  if (status) return `Telegram didn't accept the message (it answered ${status[1]}). ${KEY_HINT}`;
  if (/^TelegramRefused/.test(raw)) return `Telegram didn't accept the message. ${KEY_HINT}`;
  if (/timeout/i.test(raw)) return "Telegram didn't answer in time. Try again in a minute.";
  return 'The server could not reach Telegram. Check its internet connection.';
};

/** The sentence under "Send a test alert"; a Telegram failure is told in plain words (telegramErrorText). */
export const testResultText = (res) => {
  const email = res?.email || null;
  const emailSent = email ? Number(email.sent) || 0 : 0;
  const emailFailed = email ? Number(email.failed) || 0 : 0;
  const telegram = res?.telegram;
  let text;
  if (telegram === 'sent') text = emailSent > 0 ? `Sent to Telegram and ${emailCount(emailSent)}.` : 'Sent to Telegram.';
  else if (telegram === 'off') text = emailSent > 0 ? `Telegram is off. Sent to ${emailCount(emailSent)}.` : 'Telegram is off.';
  else {
    const why = telegramErrorText(res?.telegram_error) || "The message didn't reach Telegram.";
    text = `${why}${emailSent > 0 ? ` Sent to ${emailCount(emailSent)}.` : ''}`;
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

/**
 * 'open' (still a problem), 'fixed' (it cleared and a "Fixed" message went), 'ended' (closed without a message: the
 * day it was about ended, its alert was switched off, or its job is gone; the server marks it `closed_quietly`) or
 * 'sent' (a one-off message with nothing to fix).
 */
export const eventState = (e) => {
  if (e?.once) return 'sent';
  if (!e?.resolved_at) return 'open';
  return e.closed_quietly ? 'ended' : 'fixed';
};

const clockOf = (iso, now) => (dayKey(iso) === dayKey(now) ? fmtTime(iso) : fmtWhen(iso, now));

/** 'A background job failed · Downgrade expired plans · since 11:42 AM' / '... · fixed 12:10 PM' / '... · ended 12:00 AM' / '... · sent 9:00 AM'. */
export const eventLine = (e, now = new Date()) => {
  const state = eventState(e);
  const tail = state === 'fixed' ? `fixed ${clockOf(e.resolved_at, now)}`
    : state === 'ended' ? `ended ${clockOf(e.resolved_at, now)}`
      : state === 'sent' ? `sent ${clockOf(e.opened_at, now)}`
        : `since ${clockOf(e.opened_at, now)}`;
  const parts = [e?.title || e?.rule, e?.label, tail].filter(Boolean);
  return parts.join(' \u00b7 ');
};

/**
 * What to tell the owner about Telegram: `{ on, text, problem }`. `problem` is set when the last send since the server
 * started failed and nothing has gone out after it, with the reason in plain words (telegramErrorText).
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
    problem: failedAfter ? ['The last Telegram message could not be sent.', telegramErrorText(err.error)].filter(Boolean).join(' ') : null,
  };
};

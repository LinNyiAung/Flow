// How the App control switches read. The server keeps a `paused` flag per feature; the panel shows the opposite:
// a switch that is ON means the feature is running, OFF means it is paused. These two helpers are the only place
// that flips between the two, so what is sent to the server for a given real outcome never changes.

/** What the switch shows for a feature the server says is `paused` (or not). */
export const switchOn = (paused) => !paused;

/** The `paused` value to keep (and send) when the person moves the switch to `on`. */
export const pausedFromSwitch = (on) => !on;

/** One plain line under each switch's name. Static words keyed by the server's switch key. */
export const SWITCH_HELP = {
  chat: 'Ask Ko Toe Pwar about your money',
  voice: 'Add a transaction by speaking',
  receipts: 'Read amounts from a photo',
  budget_ideas: 'Suggested budgets from past spending',
  reports: 'Weekly and monthly insights',
  custom_reports: 'Insights for a period the person picks',
  translation: 'Insights in Myanmar and English',
  signups: 'New people can create an account',
  free_trial: 'New accounts get the free trial',
  family_new: 'People can start a new family book',
};

/**
 * The short phrases for the "N unsaved changes" bar, comparing the draft with the saved draft. A switch reads as
 * its new state ("Custom reports off"); an edited paused-message reads "Chat message".
 */
export const describeChanges = (savedDraft, draft, nameOf) => {
  if (!savedDraft || !draft) return [];
  const out = [];
  for (const [key, now] of Object.entries(draft.switches)) {
    const was = savedDraft.switches[key];
    if (!was) continue;
    const name = nameOf(key);
    if (now.paused !== was.paused) out.push(`${name} ${switchOn(now.paused) ? 'on' : 'off'}`);
    if (now.en !== was.en || now.my !== was.my) out.push(`${name} message`);
  }
  const m = draft.maintenance;
  const sm = savedDraft.maintenance;
  if (m.on !== sm.on) out.push(`Maintenance ${m.on ? 'on' : 'off'}`);
  if (m.en !== sm.en || m.my !== sm.my) out.push('Maintenance message');
  if (m.backBy !== sm.backBy) out.push('Back-by time');
  if (m.testers !== sm.testers) out.push('Testers');
  return out;
};

/** "2 unsaved changes: Chat off, Testers". */
export const changesSummary = (changes) => (
  changes.length === 0 ? '' : `${changes.length} unsaved ${changes.length === 1 ? 'change' : 'changes'}: ${changes.join(', ')}`
);

/** Two letters for a tester chip, from the start of the email ("lin.nyi@x.com" -> "LN"). */
export const testerInitials = (email) => {
  const parts = String(email ?? '').split('@')[0].split(/[^a-zA-Z0-9]+/).filter(Boolean);
  if (parts.length === 0) return '?';
  const first = parts[0][0];
  const second = parts.length > 1 ? parts[1][0] : (parts[0][1] ?? '');
  return `${first}${second}`.toUpperCase();
};

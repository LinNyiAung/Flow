import { PenLine, RefreshCw, Smartphone } from 'lucide-react';
import { refreshPlan, regenerateInsight, releaseStuckReport } from './api';
import { Button, Card } from './kit';
import { canRegenerate, canReleaseStuck, minutesSince, minutesText } from './people';
import { PersonRow } from './PersonRow';
import { useConfirm } from './ui';
import usePersonAction from './usePersonAction';
import { fmtWhen } from './yangonTime';

/**
 * "Fix it": three support tools, each written to the Activity log. Write roles only (the page doesn't render it for
 * moderators). Nothing here re-runs AI work except "Write it again", which asks first.
 */
const UserFixCard = ({ token, user, onRefresh }) => {
  const { busy, run } = usePersonAction(onRefresh);
  const askConfirm = useConfirm();
  const fix = user.fix;
  if (!fix) return null;   // a list row, before the person's own details have loaded

  const name = user.name || user.email;
  const stuckMinutes = fix.stuck_report_since ? minutesSince(fix.stuck_report_since) : 0;
  const releasable = canReleaseStuck(fix);
  const rewritable = canRegenerate(fix);

  let stuckNote = 'Nothing stuck';
  if (fix.stuck_report_since) {
    stuckNote = `Running for ${minutesText(stuckMinutes)}${releasable ? '' : '. It can be released after 5 minutes.'}`;
  }

  const release = async () => {
    const ok = await askConfirm({
      title: 'Release the stuck report?',
      message: `${name}'s report ends as failed, their use of it is given back and they get a notice that it was not created. Nothing is written again; they can ask for it again in the app.`,
      confirmLabel: 'Release it',
      tone: 'warning',
    });
    if (!ok) return;
    await run('release', () => releaseStuckReport(token, user.id), (r) => (
      r?.released > 1 ? `Released ${r.released} reports.` : 'Released. They can ask for the report again in the app.'
    ));
  };

  const rewrite = async () => {
    const ok = await askConfirm({
      title: "Write this week's insight again?",
      message: `This uses AI once, at ${name}'s own AI cost, to replace this week's insight. It can run once a day for each person.`,
      confirmLabel: 'Write it again',
      tone: 'warning',
    });
    if (!ok) return;
    await run('insight', () => regenerateInsight(token, user.id), 'Started. The new insight shows in their app when it is ready.');
  };

  const refresh = () => run('refresh', () => refreshPlan(token, user.id), (r) => {
    const n = Number(r?.devices) || 0;
    return n === 0
      ? 'No phone was reached. They have no signed-in phone with the app open right now.'
      : `Sent to ${n} ${n === 1 ? 'phone' : 'phones'}.`;
  });

  return (
    <Card title="Fix it" subtitle="For support requests. Each one is written to the Activity log.">
      <div className="flex flex-col">
        <PersonRow
          label="Custom report stuck"
          note={stuckNote}
          action={<Button size="sm" icon={RefreshCw} onClick={release} busy={busy === 'release'} disabled={!releasable}>Release it</Button>}
        />
        <PersonRow
          label="This week's insight"
          note={[
            fix.weekly_insight_at ? `Written ${fmtWhen(fix.weekly_insight_at)}` : 'Not written yet',
            !rewritable && `Again after ${fmtWhen(fix.insight_regenerate_after)}`,
          ].filter(Boolean).join('. ')}
          action={<Button size="sm" icon={PenLine} onClick={rewrite} busy={busy === 'insight'} disabled={!rewritable}>Write it again</Button>}
        />
        <PersonRow
          label="Plan limits in the app"
          note="Refresh what their phones show for their plan. Only phones with the app open get it."
          action={<Button size="sm" icon={Smartphone} onClick={refresh} busy={busy === 'refresh'}>Refresh phones</Button>}
        />
      </div>
    </Card>
  );
};

export default UserFixCard;

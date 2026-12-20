import { useEffect, useState } from 'react';
import { Download, Users } from 'lucide-react';
import { canWrite, downloadRenewalsCsv, errorMessage, fmtKs, getRenewals, isSuperAdmin } from './api';
import { actionErrorMessage } from './refusals';
import { saveBlob } from './download';
import { useNotify } from './ui';
import {
  Button, Card, DataTable, EmptyState, ErrorState, PageHeader, ReloadButton, Skeleton, StatCard,
} from './kit';
import FunnelBars from './FunnelBars';
import PaidChart from './PaidChart';
import { EndingCard, LapsedCard } from './RenewalsLists';
import { monthName, pctText } from './growthShared';
import {
  historyNote, paidChartMonths, periodText, reminderRows, renewalStat, trialRows, trialStatSub,
} from './renewalsShared';

const isNumber = (v) => typeof v === 'number' && Number.isFinite(v);
const count = (v) => (Number(v) || 0).toLocaleString('en-US');

const BarsSkeleton = ({ rows = 4 }) => (
  <div aria-busy="true" aria-label="Loading" className="flex flex-col gap-4">
    {Array.from({ length: rows }, (_, i) => (
      <div key={i} className="flex flex-col gap-1.5">
        <Skeleton className="h-3 w-2/5 max-w-[260px]" />
        <Skeleton className="h-3.5 w-full" />
      </div>
    ))}
  </div>
);

/**
 * Growth > Renewals & conversion (every role; only a super admin downloads and sees kyat): who is about to lapse, who
 * already did, how many trials turn into paid plans, and whether reminders help. Counts current accounts. "Open" goes to
 * the person's page (`onOpenUser`), where Message and the plan editor are.
 */
const Renewals = ({ token, adminRole, onOpenUser, onNavigate, refreshSignal = 0 }) => {
  const notify = useNotify();
  const canDownload = isSuperAdmin(adminRole);
  const [days, setDays] = useState(7);
  const [reloadKey, setReloadKey] = useState(0);
  const [state, setState] = useState({ key: null, data: null, error: null });
  const [busy, setBusy] = useState(false);

  // refreshSignal: the dashboard's refresh counter (a plan changed on a person's page, then Back) reloads everything.
  const key = `${refreshSignal}|${reloadKey}`;
  const loading = state.key !== key;

  useEffect(() => {
    const ctl = new AbortController();
    getRenewals(token, undefined, ctl.signal)
      .then((data) => setState({ key, data, error: null }))
      .catch((err) => {
        if (ctl.signal.aborted) return;
        console.error(err);
        setState({ key, data: null, error: actionErrorMessage(err, errorMessage(err, 'Failed to load renewals')) });
      });
    return () => ctl.abort();
  }, [token, key]);

  const reload = () => setReloadKey((k) => k + 1);

  const download = async () => {
    setBusy(true);
    try {
      const { blob, filename, truncated } = await downloadRenewalsCsv(token, 'ending', days);
      saveBlob(blob, filename);
      notify('success', truncated ? `Downloaded ${filename}. The file was cut at 10,000 rows.` : `Downloaded ${filename}.`);
    } catch (err) {
      notify('error', actionErrorMessage(err, errorMessage(err, 'Failed to download the file')));
    } finally {
      setBusy(false);
    }
  };

  const data = loading ? null : state.data;
  const error = loading ? null : state.error;
  const ready = data !== null;

  const name = monthName(data?.month);
  const renewal = ready ? renewalStat(data.renewal, name, data.grace_days) : null;
  const t = data?.trial_to_paid;
  const monthly = data?.ending_7d?.monthly_mmk;
  const chartMonths = ready ? paidChartMonths(data.paid_over_time) : [];
  const note = ready ? historyNote(data.paid_over_time?.history_start, chartMonths) : '';
  const reminders = ready ? reminderRows(data.reminders) : [];
  const trialPeriod = t ? periodText(t.from, t.to) : '';

  return (
    <div className="animate-slideIn flex flex-col gap-6">
      <PageHeader
        group="Growth"
        title="Renewals & conversion"
        description="Who is about to lapse, who already did, and how many trials turn into paid plans."
        actions={(
          <>
            {canDownload && <Button icon={Download} onClick={download} busy={busy}>Download CSV</Button>}
            <ReloadButton onClick={reload} loading={loading} />
          </>
        )}
      />

      <div className="grid gap-3 grid-cols-1 sm:grid-cols-2 lg:grid-cols-4" aria-busy={loading ? 'true' : undefined}>
        {ready ? (
          <>
            <StatCard label="Renewal rate" value={renewal.value} note={renewal.sub} />
            <StatCard label="Trial to paid" value={pctText(t.rate)} note={trialStatSub(t, t.previous_rate)} />
            <StatCard label="Ending in 7 days" value={count(data.ending_7d?.count)}
              note={isNumber(monthly) ? `About ${fmtKs(monthly)} a month` : 'Paid plans'} />
            <StatCard label="Back on Free" value={count(data.back_on_free_30d)} note="In the last 30 days" />
          </>
        ) : (
          ['Renewal rate', 'Trial to paid', 'Ending in 7 days', 'Back on Free'].map((label) => (
            <StatCard key={label} label={label} value={loading ? <Skeleton className="h-7 w-20" /> : '\u2014'} />
          ))
        )}
      </div>

      {error && <ErrorState title={error} onRetry={reload} />}

      {!error && (
        <Card
          title="Paid people over time"
          subtitle="On the last day of each month, from the plan history. Trials and gifts not counted."
        >
          {ready ? (
            <>
              <PaidChart months={chartMonths} ariaLabel="Paid people on Plus and Pro at the end of each month" />
              {note && <p className="m-0 text-xs font-medium text-muted leading-normal">{note}</p>}
            </>
          ) : (
            <div aria-busy="true" aria-label="Loading the chart"><Skeleton className="h-[200px] w-full" /></div>
          )}
        </Card>
      )}

      <EndingCard token={token} days={days} onDays={setDays} reloadKey={key} onOpenUser={onOpenUser} onRetry={reload} />

      <div className="grid gap-4 grid-cols-1 lg:grid-cols-2 items-start">
        {!error && (
          <Card title="Trial to paid" subtitle={ready ? `People who joined ${trialPeriod}, followed until today` : undefined}>
            {!ready ? (
              <BarsSkeleton />
            ) : t.joined === 0 ? (
              <EmptyState icon={Users} title={`Nobody joined ${trialPeriod}.`} />
            ) : (
              <FunnelBars rows={trialRows(t, data.trial_days)} ariaLabel={`Trial to paid, people who joined ${trialPeriod}`} />
            )}
          </Card>
        )}
        <LapsedCard token={token} reloadKey={key} onOpenUser={onOpenUser} onRetry={reload} />
      </div>

      {!error && (
        <Card
          title="Plan ending reminders"
          subtitle={ready ? `${name} \u00b7 did people renew after each reminder?` : undefined}
          actions={canWrite(adminRole) && (
            <Button size="sm" variant="ghost" onClick={() => onNavigate('numbers')}>Change timing</Button>
          )}
        >
          {!ready ? (
            <div aria-busy="true" aria-label="Loading the reminders" className="flex flex-col gap-3">
              <Skeleton className="h-4 w-full" />
              <Skeleton className="h-4 w-full" />
              <Skeleton className="h-4 w-full" />
            </div>
          ) : (
            <div className="-mx-5">
              <DataTable minWidth={520} aria-label="Plan ending reminders">
                <thead>
                  <tr>
                    <th scope="col">Reminder</th>
                    <th scope="col">When</th>
                    <th scope="col" className="!text-right">Sent</th>
                    <th scope="col" className="!text-right">Renewed after</th>
                    <th scope="col" className="!text-right">Rate</th>
                  </tr>
                </thead>
                <tbody>
                  {reminders.map((row) => (
                    <tr key={row.kind}>
                      <td className={row.kind === 'none' ? 'text-muted' : 'font-bold text-ink'}>{row.label}</td>
                      <td>{row.when}</td>
                      <td className="text-right tabular-nums">{count(row.sent)}{row.kind === 'none' ? (row.sent === 1 ? ' plan' : ' plans') : ''}</td>
                      <td className="text-right tabular-nums">{count(row.renewed)}</td>
                      <td className="text-right tabular-nums font-bold text-ink">{row.rate}</td>
                    </tr>
                  ))}
                </tbody>
              </DataTable>
            </div>
          )}
          <p className="m-0 text-xs font-medium text-muted leading-normal">
            {'\u201c'}Ending soon{'\u201d'} comes from Numbers &amp; times (2 to 14 days; this uses today&apos;s setting). The last-day reminder is fixed.
          </p>
        </Card>
      )}

      <p className="m-0 text-xs font-medium text-muted leading-normal">
        Counts current accounts. Plans an admin gave free (0 Ks) don&apos;t count as paid.
      </p>
    </div>
  );
};

export default Renewals;

import { useEffect, useState } from 'react';
import { Download, Users } from 'lucide-react';
import { downloadFunnelCsv, errorMessage, getFunnel, isSuperAdmin } from './api';
import { actionErrorMessage } from './refusals';
import { saveBlob } from './download';
import { useNotify } from './ui';
import {
  Badge, Button, Card, DataTable, EmptyState, ErrorState, PageHeader, ReloadButton, Segmented, Skeleton, StatCard, cx,
} from './kit';
import FunnelBars from './FunnelBars';
import {
  biggestDrop, changeText, defaultFunnelMonth, funnelMonths, funnelRows, monthName, notFinalText, pctText, shareShade,
  stepShare, weekLabel,
} from './growthShared';

const stepOf = (data, id) => (data?.steps || []).find((s) => s.id === id);

const LoadingBody = () => (
  <div aria-busy="true" aria-label="Loading the funnel" className="flex flex-col gap-6">
    <div className="grid gap-3 grid-cols-1 sm:grid-cols-2 lg:grid-cols-4">
      {Array.from({ length: 4 }, (_, i) => (
        <StatCard key={i} label={<Skeleton className="h-3 w-16" />} value={<Skeleton className="h-7 w-20" />} />
      ))}
    </div>
    <Card title="From sign-up to a regular user">
      {Array.from({ length: 6 }, (_, i) => (
        <div key={i} className="flex flex-col gap-1.5">
          <Skeleton className="h-3 w-2/5 max-w-[260px]" />
          <Skeleton className="h-3.5 w-full" />
        </div>
      ))}
    </Card>
  </div>
);

/** One cell of the weekly table: the share on a jade shade, or a dash when the week has not finished for everyone. */
const ShareCell = ({ share }) => {
  if (share === null || share === undefined) return <span className="text-muted">{'\u2013'}</span>;
  const shade = shareShade(share);
  const dark = shade === 'bg-jade/50' || shade === 'bg-jade/70';
  return (
    <span className={cx('inline-flex min-w-[52px] justify-center py-1.5 rounded-md font-bold', shade, dark ? 'text-on-jade' : 'text-ink')}>
      {pctText(share)}
    </span>
  );
};

const WeeklyCard = ({ weeks }) => (
  <Card title="Weekly groups" subtitle="Share of each week's new people still using the app">
    {weeks.length === 0 ? (
      <EmptyState icon={Users} title="No weeks to show yet" />
    ) : (
      <DataTable minWidth={600} aria-label="Weekly groups">
        <thead>
          <tr>
            <th className="!text-left">Joined week of</th>
            <th className="!text-right">People</th>
            <th className="!text-center">Week 1</th>
            <th className="!text-center">Week 2</th>
            <th className="!text-center">Week 3</th>
            <th className="!text-center">Week 4</th>
          </tr>
        </thead>
        <tbody>
          {weeks.map((week) => (
            <tr key={week.week_start}>
              <td className="font-bold text-ink whitespace-nowrap">{weekLabel(week.week_start)}</td>
              <td className="text-right tabular-nums">{Number(week.people).toLocaleString('en-US')}</td>
              {[0, 1, 2, 3].map((i) => (
                <td key={i} className="text-center"><ShareCell share={week.shares?.[i]} /></td>
              ))}
            </tr>
          ))}
        </tbody>
      </DataTable>
    )}
    <p className="m-0 text-xs font-medium text-muted leading-normal">
      Darker is a bigger share. A dash means the week hasn&apos;t happened yet for everyone in the group.
    </p>
  </Card>
);

/**
 * Growth > Sign-up funnel (every role; only a super admin downloads): where the people who joined in a month stop on the
 * way to using the app every week, the step that loses the most, and the weekly groups. Counts only, no person.
 */
const Funnel = ({ token, adminRole }) => {
  const notify = useNotify();
  const canDownload = isSuperAdmin(adminRole);
  const [months] = useState(() => funnelMonths(new Date()));
  const [month, setMonth] = useState(() => defaultFunnelMonth(new Date()));
  const [reloadKey, setReloadKey] = useState(0);
  const [state, setState] = useState({ key: null, data: null, error: null });
  const [busy, setBusy] = useState(false);

  const key = `${month}|${reloadKey}`;
  const loading = state.key !== key;

  useEffect(() => {
    const ctl = new AbortController();
    getFunnel(token, month, ctl.signal)
      .then((data) => setState({ key, data, error: null }))
      .catch((err) => {
        if (ctl.signal.aborted) return;
        console.error(err);
        setState({ key, data: null, error: actionErrorMessage(err, errorMessage(err, 'Failed to load the funnel')) });
      });
    return () => ctl.abort();
  }, [token, month, key]);

  const reload = () => setReloadKey((k) => k + 1);

  const download = async () => {
    setBusy(true);
    try {
      const { blob, filename } = await downloadFunnelCsv(token, month);
      saveBlob(blob, filename);
      notify('success', `Downloaded ${filename}.`);
    } catch (err) {
      notify('error', actionErrorMessage(err, errorMessage(err, 'Failed to download the file')));
    } finally {
      setBusy(false);
    }
  };

  const data = loading ? null : state.data;
  const error = loading ? null : state.error;
  const name = monthName(month);
  const rows = data ? funnelRows(data) : [];
  const signedUp = Number(stepOf(data, 'signed_up')?.count) || 0;
  const drop = data ? biggestDrop(data.steps) : null;
  const prevName = monthName(data?.previous?.month);

  const verified = stepOf(data, 'verified');
  const firstEntry = stepOf(data, 'first_entry');
  const after30 = stepOf(data, 'active_after_30');
  const after30Share = stepShare(after30);
  const after30Change = after30Share === null
    ? 'Not final yet'
    : changeText(after30Share, stepShare(stepOf(data.previous, 'active_after_30')), prevName)
      || (notFinalText(after30, signedUp) ? 'Not final yet' : '');

  return (
    <div className="animate-slideIn flex flex-col gap-6">
      <PageHeader
        group="Growth"
        title="Sign-up funnel"
        description="Where new people stop on the way to using Toe Pwar every week."
        actions={(
          <>
            {canDownload && <Button icon={Download} onClick={download} busy={busy}>Download CSV</Button>}
            <ReloadButton onClick={reload} loading={loading} />
          </>
        )}
      />

      {error ? (
        <ErrorState title={error} onRetry={reload} />
      ) : loading ? (
        <LoadingBody />
      ) : (
        <>
          <div className="grid gap-3 grid-cols-1 sm:grid-cols-2 lg:grid-cols-4">
            <StatCard label="Signed up" value={signedUp.toLocaleString('en-US')} note={name} />
            <StatCard label="Verified" value={pctText(stepShare(verified))}
              note={changeText(stepShare(verified), stepShare(stepOf(data.previous, 'verified')), prevName)} />
            <StatCard label="First entry" value={pctText(stepShare(firstEntry))} note={signedUp > 0 ? 'Of everyone who signed up' : ''} />
            <StatCard label="Active after 30 days" value={pctText(after30Share)} note={after30Change} />
          </div>

          <div className="grid gap-4 grid-cols-1 lg:grid-cols-3 items-start">
            <Card
              className={drop ? 'lg:col-span-2' : 'lg:col-span-3'}
              title="From sign-up to a regular user"
              subtitle={`People who joined in ${name}, followed until today`}
              actions={<Segmented label="Month" options={months} value={month} onChange={setMonth} />}
            >
              {signedUp === 0 ? (
                <EmptyState icon={Users} title={`Nobody signed up in ${name}.`} />
              ) : (
                <FunnelBars rows={rows} ariaLabel={`From sign-up to a regular user, ${name}`} />
              )}
              <p className="m-0 text-xs font-medium text-muted leading-normal">Counts what still exists, of current accounts.</p>
            </Card>

            {drop && (
              <Card title="Biggest drop" actions={<Badge tone="gold">{drop.label}</Badge>}>
                <p className="m-0 text-sm font-medium text-body leading-normal">
                  <b className="text-ink">{pctText(drop.share)}</b> {drop.text}.
                </p>
              </Card>
            )}
          </div>

          <WeeklyCard weeks={Array.isArray(data.weeks) ? data.weeks : []} />
        </>
      )}
    </div>
  );
};

export default Funnel;

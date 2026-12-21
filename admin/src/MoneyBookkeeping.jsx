import { useMemo, useState } from 'react';
import { Download } from 'lucide-react';
import { downloadBookkeeping, errorMessage } from './api';
import { actionErrorMessage } from './refusals';
import { saveBlob } from './download';
import { useNotify } from './ui';
import { bookkeepingMonths, defaultBookkeepingMonth } from './moneyFigures';
import { Button, Card, SelectField } from './kit';

/** Bookkeeping export (super admin): one CSV file per month for the accountant. No names or emails in it. */
export default function MoneyBookkeeping({ token }) {
  const notify = useNotify();
  const months = useMemo(() => bookkeepingMonths(new Date()), []);
  const [month, setMonth] = useState(() => defaultBookkeepingMonth(new Date()));
  const [busy, setBusy] = useState(false);
  const chosen = months.find((m) => m.value === month) ?? months[0];

  const download = async () => {
    setBusy(true);
    try {
      const { blob, filename } = await downloadBookkeeping(token, month);
      saveBlob(blob, filename);
      notify('success', `Downloaded ${filename}.`);
    } catch (err) {
      notify('error', actionErrorMessage(err, errorMessage(err, 'Could not download the file.')));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Card title="Bookkeeping export" subtitle="One file per month for your accountant" aria-label="Bookkeeping export">
      <SelectField label="Month" id="bookkeeping-month" value={month} disabled={busy} onChange={(e) => setMonth(e.target.value)} className="!max-w-[260px]">
        {months.map((m) => <option key={m.value} value={m.value}>{m.label}</option>)}
      </SelectField>
      <p className="m-0 text-sm text-body"><span className="font-bold text-ink">File:</span> CSV (opens in Excel)</p>
      <p className="m-0 text-[13px] font-medium leading-normal text-muted">
        Payments with the listed and the paid price, bills, AI cost in dollars and kyat, and the rate used. No names or emails.
      </p>
      <div>
        <Button icon={Download} variant="primary" onClick={download} busy={busy}>Download {chosen.label.replace(' (so far)', '')}</Button>
      </div>
      <p className="m-0 text-xs font-medium leading-normal text-muted">The download is written in the Activity log.</p>
    </Card>
  );
}

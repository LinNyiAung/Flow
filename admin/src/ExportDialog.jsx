import { useEffect, useState } from 'react';
import { Download } from 'lucide-react';
import { countUsers, downloadUsersCsv, errorMessage } from './api';
import { Button, Modal, NoteBar, Skeleton } from './kit';
import { EXPORT_COLUMNS, MAX_EXPORT_ROWS, exportFilterLines, listFilterParams, peopleCount, tagsById } from './people';
import { useNotify } from './ui';

/** Saves `blob` as `filename` through a short-lived object URL. */
const saveBlob = (blob, filename) => {
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = filename;
  link.style.display = 'none';
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 60000); // some browsers cancel a download whose link is revoked at once
};

/**
 * "Download users as CSV" (DialogExport): what the list is filtered by, how many people match, the columns, and
 * Download. The count and the file use exactly the list's filters and sort. When more than 10,000 people match the
 * file holds the first 10,000 and the pop-up says so. Write roles only (the file holds full emails).
 */
const ExportDialog = ({ token, filters, sort, tags, onClose }) => {
  const notify = useNotify();
  const [count, setCount] = useState(null);
  const [countError, setCountError] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [cutAt, setCutAt] = useState(null);   // set after a download that was cut at the limit

  const params = listFilterParams(filters);
  const paramsKey = JSON.stringify(params);
  useEffect(() => {
    const controller = new AbortController();
    countUsers(token, JSON.parse(paramsKey), controller.signal)
      .then((data) => setCount(Number(data?.count) || 0))
      .catch((err) => { if (!controller.signal.aborted) setCountError(errorMessage(err, 'Could not count the people')); });
    return () => controller.abort();
  }, [token, paramsKey]);

  const lines = exportFilterLines(filters, tagsById(tags));

  const download = async () => {
    setBusy(true);
    setError('');
    try {
      const { blob, filename, truncated } = await downloadUsersCsv(token, { ...params, sort });
      saveBlob(blob, filename);
      if (truncated) {
        setCutAt(filename);
        notify('info', `Downloaded ${filename}: only the first ${MAX_EXPORT_ROWS.toLocaleString('en-US')} were included.`);
        setBusy(false);
        return;
      }
      notify('success', `Downloaded ${filename}.`);
      onClose();
    } catch (err) {
      setError(errorMessage(err, 'Failed to download the file'));
      setBusy(false);
    }
  };

  return (
    <Modal
      title="Download users as CSV"
      size="md"
      onClose={busy ? () => {} : onClose}
      footer={cutAt ? (
        <Button variant="primary" onClick={onClose}>Close</Button>
      ) : (
        <>
          <Button onClick={onClose} disabled={busy}>Cancel</Button>
          <Button variant="primary" icon={Download} onClick={download} busy={busy}>Download</Button>
        </>
      )}
    >
      <div className="flex gap-3.5 items-start">
        <span aria-hidden="true" className="flex-shrink-0 w-10 h-10 rounded-xl bg-jade-container text-jade inline-flex items-center justify-center">
          <Download size={20} />
        </span>
        <div className="flex flex-col gap-1.5 min-w-0">
          {countError ? (
            <p className="m-0 text-red break-words">{countError}</p>
          ) : count === null ? (
            <span aria-busy="true" aria-label="Counting people"><Skeleton className="h-4 w-56" /></span>
          ) : (
            <p className="m-0 leading-[1.55] break-words">
              A spreadsheet file. <b className="text-ink">{peopleCount(count)}</b> match your filters.
              {count > MAX_EXPORT_ROWS && ` The first ${MAX_EXPORT_ROWS.toLocaleString('en-US')} are downloaded.`}
            </p>
          )}
          <p className="m-0 text-[13px] text-muted">Their entries are never included.</p>
        </div>
      </div>

      <div className="flex flex-col gap-1.5">
        <span className="text-xs font-bold text-body">Filters</span>
        {lines.length === 0 ? (
          <span>No filters: everyone</span>
        ) : (
          <ul className="m-0 pl-5 flex flex-col gap-0.5 break-words">
            {lines.map((line) => <li key={line}>{line}</li>)}
          </ul>
        )}
      </div>

      <div className="flex flex-col gap-1.5">
        <span className="text-xs font-bold text-body">Columns</span>
        <ul className="m-0 p-0 list-none grid grid-cols-2 gap-x-4 gap-y-0.5">
          {EXPORT_COLUMNS.map((column) => <li key={column}>{column}</li>)}
        </ul>
      </div>

      {cutAt && (
        <p role="status" className="m-0 p-3 rounded-xl bg-gold-container text-gold text-sm font-semibold break-words">
          {cutAt} was saved, but only the first {MAX_EXPORT_ROWS.toLocaleString('en-US')} were included. Narrow the filters to get the rest.
        </p>
      )}
      {error && <div role="alert" className="text-xs text-red break-words">{error}</div>}

      <NoteBar>The download is written in the Activity log with your name.</NoteBar>
    </Modal>
  );
};

export default ExportDialog;

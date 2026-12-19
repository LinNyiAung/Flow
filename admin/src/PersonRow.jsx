import { cx } from './kit';

/**
 * One row inside a person's card (Sign-in, Fix it): a bold `label` with a muted `note` under it, and the `action`
 * (a button or a badge) at the right. `tone="red"` makes it the red warning row.
 */
export const PersonRow = ({ label, note, action, tone }) => (
  <div
    className={cx(
      'flex flex-wrap items-center justify-between gap-x-3 gap-y-2 py-3 min-w-0',
      tone === 'red' ? 'px-3.5 rounded-xl bg-red-container text-red-deep' : 'border-b border-line-soft last:border-b-0',
    )}
  >
    <div className="flex flex-col gap-0.5 min-w-0 flex-1 basis-[180px]">
      <span className={cx('text-sm font-semibold break-words', tone === 'red' ? 'text-red-deep' : 'text-ink')}>{label}</span>
      {note && <span className={cx('text-xs break-words', tone === 'red' ? 'text-red-deep' : 'text-muted')}>{note}</span>}
    </div>
    {action}
  </div>
);

export default PersonRow;

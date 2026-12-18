import { cx } from './cx';

/** A number with a label above it and an optional note below. Same box as the real thing in the loading state. */
export const StatCard = ({ label, value, note, className }) => (
  <section
    className={cx(
      'bg-card border border-line rounded-2xl shadow-[0_1px_2px_rgba(16,24,21,0.05)] px-[18px] py-4 flex flex-col gap-1 min-w-0 box-border',
      className,
    )}
  >
    <div className="text-[13px] font-semibold text-body">{label}</div>
    <div className="text-[28px] leading-tight font-extrabold tracking-[-0.5px] text-ink tabular-nums break-words">{value}</div>
    {note != null && note !== '' && <div className="text-[13px] font-medium text-muted">{note}</div>}
  </section>
);

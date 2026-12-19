import { cx } from './cx';

/**
 * The dark bar that says what is unsaved, with Discard and a save button at the right (the design's App control
 * and Plans bar). `summary` is the sentence ("1 unsaved change: Custom reports off"); `children` are extra buttons
 * placed before Discard. Dark in both themes, like a toast.
 */
export const UnsavedBar = ({ summary, onDiscard, onSave, saveLabel = 'Save changes', busy = false, disabled = false, className, children }) => (
  <div
    role="status"
    className={cx('flex flex-wrap items-center gap-3 px-4 py-3 rounded-2xl bg-toast text-on-toast box-border', className)}
  >
    <span aria-hidden="true" className="w-2 h-2 rounded-full bg-toast-accent flex-shrink-0" />
    <span className="text-sm font-semibold min-w-0 break-words">{summary}</span>
    <span className="flex-1" />
    {children}
    <button
      type="button"
      onClick={onDiscard}
      disabled={busy}
      className="h-9 px-3.5 rounded-full border-0 bg-transparent text-toast-accent text-sm font-bold cursor-pointer disabled:opacity-60 disabled:cursor-not-allowed focus-visible:outline focus-visible:outline-2 focus-visible:outline-toast-accent"
    >
      Discard
    </button>
    <button
      type="button"
      onClick={onSave}
      disabled={busy || disabled}
      aria-busy={busy ? 'true' : undefined}
      className="h-9 px-4 rounded-full border-0 bg-toast-accent text-on-toast-accent text-sm font-bold cursor-pointer disabled:opacity-60 disabled:cursor-not-allowed focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-toast-accent"
    >
      {saveLabel}
    </button>
  </div>
);

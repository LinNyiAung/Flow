import { cx } from '../kit';

/** The page behind sign-in, forgot password and the session check: a centred card on the page colour. */
export const AuthPage = ({ children, footer = 'For Toe Pwar staff only.', className }) => (
  <div className="min-h-screen box-border flex flex-col items-center justify-center gap-6 px-5 py-10 bg-page text-ink font-sans">
    <div className={cx(
      'w-full max-w-[400px] box-border bg-card border border-line rounded-3xl px-8 py-9 flex flex-col gap-5',
      'shadow-[0_8px_30px_rgba(16,24,21,0.08)]',
      className,
    )}
    >
      {children}
    </div>
    {footer && <p className="m-0 text-xs text-muted">{footer}</p>}
  </div>
);

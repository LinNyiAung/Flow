import { useRef, useState } from 'react';
import { AlertCircle } from 'lucide-react';
import { ApiError, errorMessage, requestAdminReset, resetAdminPassword } from './api';
import { Button, TextField, cx, errorClass, labelClass } from './kit';
import { AuthPage } from './shell/AuthPage';
import { BrandMark } from './shell/BrandMark';

const LINK = 'bg-transparent border-0 p-0 text-sm font-bold text-jade hover:text-jade-deep cursor-pointer disabled:opacity-50 disabled:cursor-not-allowed focus-visible:outline focus-visible:outline-2 focus-visible:outline-jade';
const SUBMIT = 'w-full !h-12 text-[15px]';
const CODE_LENGTH = 6;

const serverError = (err) =>
  err instanceof ApiError ? errorMessage(err, 'Something went wrong. Try again.') : "Couldn't reach the server. Try again.";

const Steps = ({ step }) => (
  <div aria-label={`Step ${step} of 2`} className="flex gap-1.5 justify-center">
    {[1, 2].map((n) => (
      <span key={n} className={cx('w-7 h-1 rounded-sm', n <= step ? 'bg-jade' : 'bg-track')} />
    ))}
  </div>
);

const Heading = ({ title, children }) => (
  <div className="flex flex-col items-center gap-3 text-center">
    <BrandMark size={48} />
    <h1 className="m-0 text-[22px] font-extrabold tracking-tight text-ink">{title}</h1>
    <p className="m-0 text-sm text-muted leading-normal break-words max-w-full">{children}</p>
  </div>
);

/**
 * Six boxes for the code. The value is one string of digits (`value`); typing, pasting or a one-time-code autofill
 * that brings several digits at once fills the boxes in order. Backspace on an empty box goes back one.
 */
const CodeBoxes = ({ value, onChange, onBlur, error }) => {
  const refs = useRef([]);
  const focusBox = (i) => refs.current[Math.max(0, Math.min(CODE_LENGTH - 1, i))]?.focus();

  const put = (i, raw) => {
    const digits = raw.replace(/\D/g, '');
    if (!digits) {
      if (raw === '') onChange(value.slice(0, i) + value.slice(i + 1));
      return;
    }
    // Overwrite from this box on, keeping what comes after the digits that were typed or pasted.
    const next = (value.slice(0, i) + digits + value.slice(i + digits.length)).slice(0, CODE_LENGTH);
    onChange(next);
    focusBox(Math.min(i + digits.length, next.length, CODE_LENGTH - 1));
  };

  return (
    <div className="flex flex-col gap-1.5">
      <span id="code-label" className={labelClass}>6-digit code</span>
      <div
        role="group"
        aria-labelledby="code-label"
        className="flex gap-2 justify-between"
        onBlur={(e) => { if (!e.currentTarget.contains(e.relatedTarget)) onBlur(); }}
      >
        {Array.from({ length: CODE_LENGTH }, (_, i) => (
          <input
            key={i}
            ref={(el) => { refs.current[i] = el; }}
            aria-label={`Digit ${i + 1}`}
            aria-invalid={error ? 'true' : undefined}
            type="text"
            inputMode="numeric"
            autoComplete={i === 0 ? 'one-time-code' : 'off'}
            autoFocus={i === 0}
            value={value[i] ?? ''}
            onChange={(e) => put(i, e.target.value)}
            onFocus={(e) => e.target.select()}
            onKeyDown={(e) => {
              if (e.key === 'Backspace' && !value[i] && i > 0) { e.preventDefault(); onChange(value.slice(0, i - 1)); focusBox(i - 1); }
              else if (e.key === 'ArrowLeft') { e.preventDefault(); focusBox(i - 1); }
              else if (e.key === 'ArrowRight') { e.preventDefault(); focusBox(i + 1); }
            }}
            onPaste={(e) => { e.preventDefault(); put(i, e.clipboardData.getData('text')); }}
            className={cx(
              'flex-1 min-w-0 max-w-[44px] h-[52px] box-border text-center rounded-xl border bg-card text-[22px] font-extrabold text-ink',
              'focus:outline-none focus:border-jade focus:ring-2 focus:ring-jade/25',
              error ? 'border-red' : 'border-outline',
            )}
          />
        ))}
      </div>
      {error && <span role="alert" className={errorClass}>{error}</span>}
    </div>
  );
};

const ForgotPassword = ({ initialEmail = '', onDone, onBack }) => {
  const [step, setStep] = useState(1);
  const [email, setEmail] = useState(initialEmail);
  const [code, setCode] = useState('');
  const [password, setPassword] = useState('');
  const [confirm, setConfirm] = useState('');
  const [touched, setTouched] = useState({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [info, setInfo] = useState('');

  const touch = (name) => setTouched((t) => ({ ...t, [name]: true }));

  const emailOk = email.trim() !== '' && email.includes('@');
  const codeOk = /^\d{6}$/.test(code);
  const passwordOk = password.length >= 8;
  const confirmOk = confirm === password;

  const sendCode = async (e) => {
    e.preventDefault();
    if (busy || !emailOk) return;
    setBusy(true);
    setError('');
    try {
      const data = await requestAdminReset(email.trim());
      setInfo(data?.message || 'If that email belongs to an admin, a code is on its way.');
      setCode('');
      setPassword('');
      setConfirm('');
      setTouched({});
      setStep(2);
    } catch (err) {
      setError(serverError(err));
    } finally {
      setBusy(false);
    }
  };

  const setNewPassword = async (e) => {
    e.preventDefault();
    if (busy || !(codeOk && passwordOk && confirmOk)) return;
    setBusy(true);
    setError('');
    try {
      const data = await resetAdminPassword({
        email: email.trim(), code, new_password: password, confirm_password: confirm,
      });
      onDone(email.trim(), data?.message || 'Password changed. Sign in with your new password.');
    } catch (err) {
      setError(serverError(err));
      setCode('');
      setBusy(false);
    }
  };

  const sendNewCode = () => {
    setError('');
    setTouched({});
    setStep(1);
  };

  const errorBox = error && (
    <div role="alert" className="flex items-center gap-3 p-3 rounded-xl bg-red-container text-red-deep text-sm font-medium">
      <AlertCircle size={18} aria-hidden="true" className="flex-shrink-0 text-red" />
      <span className="min-w-0 break-words">{error}</span>
    </div>
  );

  if (step === 1) {
    return (
      <AuthPage>
        <Steps step={1} />
        <Heading title="Reset your password">Enter your admin email and we will send you a 6-digit code.</Heading>
        <form onSubmit={sendCode} className="flex flex-col gap-5 m-0" noValidate>
          {errorBox}
          <TextField
            label="Email" type="email" value={email} autoFocus autoComplete="email"
            onChange={(e) => setEmail(e.target.value)} onBlur={() => touch('email')}
            error={touched.email && !emailOk ? 'Enter a valid email address.' : undefined}
          />
          <Button type="submit" variant="primary" busy={busy} disabled={!emailOk} className={SUBMIT}>
            {busy ? 'Sending...' : 'Send code'}
          </Button>
          <button type="button" className={cx(LINK, 'self-center')} disabled={busy} onClick={() => onBack(email)}>Back to sign in</button>
        </form>
      </AuthPage>
    );
  }

  return (
    <AuthPage>
      <Steps step={2} />
      <Heading title="Check your email">{info}</Heading>
      <form onSubmit={setNewPassword} className="flex flex-col gap-5 m-0" noValidate>
        {errorBox}
        <CodeBoxes
          value={code}
          onChange={(next) => setCode(next.replace(/\D/g, '').slice(0, CODE_LENGTH))}
          onBlur={() => touch('code')}
          error={touched.code && !codeOk ? 'Enter the 6-digit code from the email.' : undefined}
        />
        <TextField
          label="New password" type="password" value={password} autoComplete="new-password"
          onChange={(e) => setPassword(e.target.value)} onBlur={() => touch('password')}
          hint="Use at least 8 characters."
          error={touched.password && !passwordOk ? 'Use at least 8 characters.' : undefined}
        />
        <TextField
          label="Confirm new password" type="password" value={confirm} autoComplete="new-password"
          onChange={(e) => setConfirm(e.target.value)} onBlur={() => touch('confirm')}
          error={touched.confirm && !confirmOk ? 'The two passwords do not match.' : undefined}
        />
        <Button type="submit" variant="primary" busy={busy} disabled={!(codeOk && passwordOk && confirmOk)} className={SUBMIT}>
          {busy ? 'Saving...' : 'Set new password'}
        </Button>
        <div className="flex items-center justify-between gap-3 flex-wrap">
          <button type="button" className={LINK} disabled={busy} onClick={sendNewCode}>Send a new code</button>
          <button type="button" className={LINK} disabled={busy} onClick={() => onBack(email)}>Back to sign in</button>
        </div>
      </form>
    </AuthPage>
  );
};

export default ForgotPassword;

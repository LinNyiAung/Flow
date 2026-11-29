import { useState } from 'react';
import { AlertCircle, CheckCircle, Loader2 } from 'lucide-react';
import { ApiError, errorMessage, requestAdminReset, resetAdminPassword } from './api';

const INPUT = 'w-full px-4 py-3.5 bg-slate-800/50 border border-slate-600/30 rounded-xl text-slate-100 text-[15px] outline-none transition-all duration-200 focus:border-blue-500 focus:bg-slate-800/80';
const LABEL = 'block text-slate-300 text-sm font-semibold mb-2 tracking-wide';
const LINK = 'text-sm text-blue-400 hover:text-blue-300 transition-colors cursor-pointer disabled:opacity-50 disabled:cursor-not-allowed';

const serverError = (err) =>
  err instanceof ApiError ? errorMessage(err, 'Something went wrong. Try again.') : "Couldn't reach the server. Try again.";

const FieldError = ({ show, children }) =>
  show ? <p className="text-red-400 text-xs mt-1.5">{children}</p> : null;

const PrimaryButton = ({ busy, disabled, busyLabel, children }) => (
  <button type="submit" disabled={disabled || busy}
    className={`w-full py-4 rounded-xl text-white text-base font-semibold transition-all duration-300 shadow-lg tracking-wide flex items-center justify-center gap-2 ${disabled || busy ? 'bg-slate-600 cursor-not-allowed' : 'bg-gradient-to-br from-blue-500 to-violet-500 hover:-translate-y-0.5 hover:shadow-blue-500/40 shadow-blue-500/30 cursor-pointer'}`}>
    {busy && <Loader2 size={18} className="animate-spin" />}
    {busy ? busyLabel : children}
  </button>
);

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
    <div className="bg-red-500/10 border border-red-500/30 rounded-xl p-3 flex items-center gap-3 animate-slideUp">
      <AlertCircle size={18} className="text-red-500 flex-shrink-0" />
      <span className="text-red-300 text-sm">{error}</span>
    </div>
  );

  if (step === 1) {
    return (
      <form onSubmit={sendCode} className="space-y-5" noValidate>
        <p className="text-slate-300 text-sm text-center">Enter your admin email and we will send you a 6-digit code.</p>
        {errorBox}
        <div>
          <label className={LABEL}>Email Address</label>
          <input type="email" value={email} autoFocus autoComplete="email"
            onChange={(e) => setEmail(e.target.value)} onBlur={() => touch('email')} className={INPUT} />
          <FieldError show={touched.email && !emailOk}>Enter a valid email address.</FieldError>
        </div>
        <PrimaryButton busy={busy} disabled={!emailOk} busyLabel="Sending...">Send code</PrimaryButton>
        <div className="text-center">
          <button type="button" className={LINK} disabled={busy} onClick={() => onBack(email)}>Back to sign in</button>
        </div>
      </form>
    );
  }

  return (
    <form onSubmit={setNewPassword} className="space-y-5" noValidate>
      <div className="bg-emerald-500/10 border border-emerald-500/30 rounded-xl p-3 flex items-center gap-3">
        <CheckCircle size={18} className="text-emerald-400 flex-shrink-0" />
        <span className="text-emerald-300 text-sm">{info}</span>
      </div>
      {errorBox}
      <div>
        <label className={LABEL}>6-digit code</label>
        <input type="text" inputMode="numeric" maxLength={6} value={code} autoFocus autoComplete="one-time-code"
          onChange={(e) => setCode(e.target.value.replace(/\D/g, '').slice(0, 6))}
          onBlur={() => touch('code')} className={`${INPUT} tracking-[0.4em]`} />
        <FieldError show={touched.code && !codeOk}>Enter the 6-digit code from the email.</FieldError>
      </div>
      <div>
        <label className={LABEL}>New password</label>
        <input type="password" value={password} autoComplete="new-password"
          onChange={(e) => setPassword(e.target.value)} onBlur={() => touch('password')} className={INPUT} />
        <FieldError show={touched.password && !passwordOk}>Use at least 8 characters.</FieldError>
      </div>
      <div>
        <label className={LABEL}>Confirm new password</label>
        <input type="password" value={confirm} autoComplete="new-password"
          onChange={(e) => setConfirm(e.target.value)} onBlur={() => touch('confirm')} className={INPUT} />
        <FieldError show={touched.confirm && !confirmOk}>The two passwords do not match.</FieldError>
      </div>
      <PrimaryButton busy={busy} disabled={!(codeOk && passwordOk && confirmOk)} busyLabel="Saving...">Set new password</PrimaryButton>
      <div className="flex items-center justify-between gap-3 flex-wrap">
        <button type="button" className={LINK} disabled={busy} onClick={sendNewCode}>Send a new code</button>
        <button type="button" className={LINK} disabled={busy} onClick={() => onBack(email)}>Back to sign in</button>
      </div>
    </form>
  );
};

export default ForgotPassword;

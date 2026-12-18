import { AlertCircle, CheckCircle } from 'lucide-react';

export const ErrorBox = ({ lines }) => (lines?.length > 0 ? (
  <div role="alert" className="px-4 py-3 bg-red-container text-red-deep rounded-xl text-[13px] font-medium space-y-1">
    {lines.map((e, i) => (
      <div key={i} className="flex items-start gap-2 min-w-0">
        <AlertCircle size={15} aria-hidden="true" className="flex-shrink-0 mt-px text-red" />
        <span className="min-w-0 break-words">{e}</span>
      </div>
    ))}
  </div>
) : null);

export const NoticeBox = ({ text }) => (text ? (
  <div className="px-4 py-3 bg-jade-container text-jade-deep rounded-xl text-[13px] font-medium flex items-start gap-2">
    <CheckCircle size={15} aria-hidden="true" className="flex-shrink-0 mt-px text-jade" /> <span className="min-w-0 break-words">{text}</span>
  </div>
) : null);


// --- Pieces ---
export const Counter = ({ value, max }) => (
  <div className={`text-xs mt-1 ${value.length > max ? 'text-red' : 'text-muted'}`}>{value.length}/{max} characters</div>
);

export const Toggle = ({ checked, onChange, label, disabled }) => (
  <button
    type="button"
    role="switch"
    aria-checked={checked}
    aria-label={label}
    disabled={disabled}
    onClick={() => onChange(!checked)}
    className={`relative w-10 h-6 rounded-full flex-shrink-0 border-0 p-0 cursor-pointer transition-colors focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-jade disabled:opacity-60 disabled:cursor-not-allowed ${checked ? 'bg-jade-fill' : 'bg-outline'}`}
  >
    <span className={`absolute top-0.5 left-0.5 w-5 h-5 rounded-full bg-on-jade shadow-sm transition-transform ${checked ? 'translate-x-4' : ''}`} />
  </button>
);

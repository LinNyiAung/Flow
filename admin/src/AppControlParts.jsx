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

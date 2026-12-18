// Shared look of the form controls (TextField, SelectField, TextArea, and the amount box in ui.jsx).
export const labelClass = 'text-xs font-bold text-body';
export const hintClass = 'text-xs text-muted break-words';
export const errorClass = 'text-xs text-red break-words';

const controlBase = 'w-full min-w-0 box-border border border-outline rounded-xl bg-card text-sm font-medium text-ink '
  + 'placeholder:text-muted/70 focus:outline-none focus:border-jade focus:ring-2 focus:ring-jade/25 '
  + 'disabled:opacity-60 disabled:cursor-not-allowed aria-[invalid=true]:border-red';

export const inputClass = `${controlBase} h-10 px-3.5`;
export const selectClass = `${controlBase} h-10 pl-3.5 pr-9 appearance-none`;
export const textAreaClass = `${controlBase} min-h-[88px] px-3.5 py-2.5 leading-relaxed resize-y`;

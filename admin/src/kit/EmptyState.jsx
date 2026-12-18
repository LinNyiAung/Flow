/** Says why a list is empty and, where it helps, what to do next. `icon` is an icon component; `action` is a node (a Button). */
export const EmptyState = ({ icon: Icon, title, text, action }) => (
  <div className="flex flex-col items-center gap-2 px-2 py-[18px] text-center rounded-xl bg-page">
    {Icon && (
      <span className="w-11 h-11 rounded-full bg-card border border-line text-muted inline-flex items-center justify-center">
        <Icon size={20} aria-hidden="true" />
      </span>
    )}
    <b className="text-[15px] text-ink break-words max-w-full">{title}</b>
    {text && <span className="text-[13px] leading-snug text-muted break-words max-w-full">{text}</span>}
    {action}
  </div>
);

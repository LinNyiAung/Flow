/** The top of a page: small group name, the title, a line of help, and the page's buttons on the right. */
export const PageHeader = ({ group, title, description, actions }) => (
  <header className="flex flex-wrap items-end justify-between gap-4">
    <div className="flex flex-col gap-1 min-w-0">
      {group && <div className="text-xs font-extrabold tracking-[0.06em] uppercase text-jade">{group}</div>}
      <h1 tabIndex={-1} className="m-0 focus:outline-none text-[22px] md:text-[28px] leading-tight font-extrabold tracking-[-0.4px] text-ink break-words">{title}</h1>
      {description && <p className="m-0 max-w-[640px] text-sm leading-normal text-muted">{description}</p>}
    </div>
    {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
  </header>
);

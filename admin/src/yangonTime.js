const yangon = new Intl.DateTimeFormat('en-GB', {
  timeZone: 'Asia/Yangon',
  day: 'numeric',
  month: 'short',
  year: 'numeric',
  hour: '2-digit',
  minute: '2-digit',
  hour12: false,
});

/** An ISO string -> Yangon wall time like "5 Dec 2026, 09:00" ('' when missing or invalid). */
export const fmtYangonDateTime = (iso) => {
  if (!iso) return '';
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? '' : yangon.format(d);
};

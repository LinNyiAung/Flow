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

/** The hour (0-23) in Yangon. */
export const yangonHour = (date = new Date()) => {
  const h = Number(new Intl.DateTimeFormat('en-GB', { timeZone: 'Asia/Yangon', hour: '2-digit', hour12: false }).format(date));
  return h % 24;   // some engines write midnight as 24
};

/** "Good morning" before noon, "Good afternoon" until 17:00, "Good evening" after. */
export const greetingFor = (hour) => (hour < 12 ? 'Good morning' : hour < 17 ? 'Good afternoon' : 'Good evening');

/** "Friday, 18 December" in Yangon. */
export const fmtYangonDay = (date = new Date()) => {
  const parts = Object.fromEntries(new Intl.DateTimeFormat('en-GB', { timeZone: 'Asia/Yangon', weekday: 'long', day: 'numeric', month: 'long' })
    .formatToParts(date).map((p) => [p.type, p.value]));
  return `${parts.weekday}, ${parts.day} ${parts.month}`;   // built from parts so the comma never depends on the engine
};

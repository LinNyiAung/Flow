/** The hour (0-23) in Yangon. */
export const yangonHour = (date = new Date()) => {
  const h = Number(new Intl.DateTimeFormat('en-GB', { timeZone: 'Asia/Yangon', hour: '2-digit', hour12: false }).format(date));
  return h % 24;   // some engines write midnight as 24
};

/** "Good morning" before noon, "Good afternoon" until 17:00, "Good evening" after. */
export const greetingFor = (hour) => (hour < 12 ? 'Good morning' : hour < 17 ? 'Good afternoon' : 'Good evening');

// ─── Shared day / time formats (all in Yangon time) ───────────────────────────
// Use these instead of toLocaleString / toLocaleDateString anywhere a time is shown.
const NO_DATE = '—';
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];   // fixed: some engines write "Sept"
const MONTHS_LONG = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];
const WEEKDAYS_LONG = ['Sunday', 'Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday'];
const clock = new Intl.DateTimeFormat('en-GB', {
  timeZone: 'Asia/Yangon', year: 'numeric', month: 'numeric', day: 'numeric', hour: 'numeric', minute: 'numeric', second: 'numeric', hourCycle: 'h23',
});

/** A Date, or an ISO string / number, as a Date; null when missing or invalid. */
const toDate = (value) => {
  if (value === null || value === undefined || value === '') return null;
  const d = value instanceof Date ? value : new Date(value);
  return Number.isNaN(d.getTime()) ? null : d;
};

/** { year, month (1-12), day, hour, minute, second, weekday (0 = Sunday) } on the Yangon clock. */
const yangonParts = (d) => {
  const p = Object.fromEntries(clock.formatToParts(d).map((x) => [x.type, x.value]));
  const year = Number(p.year);
  const month = Number(p.month);
  const day = Number(p.day);
  return {
    year, month, day, hour: Number(p.hour) % 24, minute: Number(p.minute), second: Number(p.second),
    weekday: new Date(Date.UTC(year, month - 1, day)).getUTCDay(),
  };
};

/** How many Yangon calendar days `d` is before `now` (0 = same day, 1 = yesterday, negative = later). */
const dayDiff = (d, now) => {
  const a = yangonParts(d);
  const b = yangonParts(now);
  return Math.round((Date.UTC(b.year, b.month - 1, b.day) - Date.UTC(a.year, a.month - 1, a.day)) / 86400000);
};

/** "3 Mar 2026" ("—" when there is no date). */
export const fmtDay = (value) => {
  const d = toDate(value);
  if (!d) return NO_DATE;
  const p = yangonParts(d);
  return `${p.day} ${MONTHS[p.month - 1]} ${p.year}`;
};

/** "16 Dec" (never with a year; "—" when there is no date). */
export const fmtDayMonth = (value) => {
  const d = toDate(value);
  if (!d) return NO_DATE;
  const p = yangonParts(d);
  return `${p.day} ${MONTHS[p.month - 1]}`;
};

/** "Today", "Yesterday", "16 Dec" (this year) or "16 Dec 2025" (another year). `now` is for tests. */
export const fmtRelativeDay = (value, now = new Date()) => {
  const d = toDate(value);
  if (!d) return NO_DATE;
  const diff = dayDiff(d, now);
  if (diff === 0) return 'Today';
  if (diff === 1) return 'Yesterday';
  const p = yangonParts(d);
  const sameYear = p.year === yangonParts(now).year;
  return `${p.day} ${MONTHS[p.month - 1]}${sameYear ? '' : ` ${p.year}`}`;
};

/** "7:31 AM" on the Yangon clock. */
export const fmtTime = (value) => {
  const d = toDate(value);
  if (!d) return NO_DATE;
  const p = yangonParts(d);
  return `${p.hour % 12 || 12}:${String(p.minute).padStart(2, '0')} ${p.hour < 12 ? 'AM' : 'PM'}`;
};

/** "Today, 7:31 AM", "Yesterday, 10:30 AM", "12 Dec, 10:14 AM", "12 Dec 2025, 10:14 AM". */
export const fmtWhen = (value, now = new Date()) => {
  if (!toDate(value)) return NO_DATE;
  return `${fmtRelativeDay(value, now)}, ${fmtTime(value)}`;
};

/** "Just now", "40 min ago", "5 h ago", "Yesterday", "2 days ago", then "10 Dec" / "10 Dec 2025". */
export const fmtAgo = (value, now = new Date()) => {
  const d = toDate(value);
  if (!d) return NO_DATE;
  const minutes = Math.floor((now.getTime() - d.getTime()) / 60000);
  const diff = dayDiff(d, now);
  if (minutes < 1) return diff <= 0 ? 'Just now' : fmtRelativeDay(d, now);   // a time slightly in the future counts as now
  if (minutes < 60) return `${minutes} min ago`;
  if (minutes < 1440 && diff === 0) return `${Math.floor(minutes / 60)} h ago`;
  if (diff === 1) return 'Yesterday';
  if (diff >= 2 && diff <= 6) return `${diff} days ago`;
  return fmtRelativeDay(d, now);
};

/** "Friday, 18 December" in Yangon. */
export const fmtYangonDay = (date = new Date()) => {
  const p = yangonParts(date);
  return `${WEEKDAYS_LONG[p.weekday]}, ${p.day} ${MONTHS_LONG[p.month - 1]}`;
};

/** "3 March 2027" in Yangon time; "—" when there is no date. */
export const fmtLongDay = (value) => {
  const d = toDate(value);
  if (!d) return NO_DATE;
  const p = yangonParts(d);
  return `${p.day} ${MONTHS_LONG[p.month - 1]} ${p.year}`;
};

/** "Fri 18 Dec" on the Yangon calendar ('' when the value is missing or invalid). */
export const fmtYangonWeekdayDay = (value) => {
  const d = toDate(value);
  if (!d) return '';
  const p = yangonParts(d);
  return `${WEEKDAYS_LONG[p.weekday].slice(0, 3)} ${p.day} ${MONTHS[p.month - 1]}`;
};

/** "Fri 18 Dec, 6:00 PM" on the Yangon clock ('' when the value is missing or invalid). */
export const fmtYangonSchedule = (value) => {
  const day = fmtYangonWeekdayDay(value);
  return day ? `${day}, ${fmtTime(value)}` : '';
};

/** "11:42:05 AM" in Yangon time ('' for no date): the exact time, for a tooltip. */
export const fmtClockSeconds = (value) => {
  const d = toDate(value);
  if (!d) return '';
  const p = yangonParts(d);
  return `${p.hour % 12 || 12}:${String(p.minute).padStart(2, '0')}:${String(p.second).padStart(2, '0')} ${p.hour < 12 ? 'AM' : 'PM'}`;
};

/** The Yangon calendar day as "2026-12-18" ('' for no date). */
export const dayKey = (value) => {
  const d = toDate(value);
  if (!d) return '';
  const p = yangonParts(d);
  return `${p.year}-${String(p.month).padStart(2, '0')}-${String(p.day).padStart(2, '0')}`;
};

/** "Today, 18 December", "Yesterday, 17 December", "Friday, 12 December", "Friday, 12 December 2025" (Yangon time). */
export const dayHeading = (value, now = new Date()) => {
  const d = toDate(value);
  if (!d) return 'No date';
  const p = yangonParts(d);
  const dayMonth = `${p.day} ${MONTHS_LONG[p.month - 1]}`;
  const diff = dayDiff(d, now);
  if (diff === 0) return `Today, ${dayMonth}`;
  if (diff === 1) return `Yesterday, ${dayMonth}`;
  const sameYear = p.year === yangonParts(now).year;
  return `${WEEKDAYS_LONG[p.weekday]}, ${dayMonth}${sameYear ? '' : ` ${p.year}`}`;
};

import { Eye } from 'lucide-react';
import { cx } from './cx';

/** The words every page shows a moderator (from the design's Mod* screens). */
export const MODERATOR_NOTE = 'You can view everything here but not change it. Ask a super admin if you need to edit.';

/**
 * The design's blue note bar: an eye icon and one sentence, 14 px radius, full width. `children` replaces the
 * moderator sentence when another note is needed. The shell shows it once for moderators; pages never repeat it.
 */
export const NoteBar = ({ children = MODERATOR_NOTE, className }) => (
  <div
    role="note"
    className={cx('flex items-center gap-2.5 px-4 py-3 rounded-[14px] bg-blue-container text-blue text-sm font-semibold leading-normal', className)}
  >
    <Eye size={18} aria-hidden="true" className="flex-shrink-0" />
    <span className="min-w-0 break-words">{children}</span>
  </div>
);

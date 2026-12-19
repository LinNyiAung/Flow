import { useState, useRef, useEffect, useLayoutEffect, useId } from 'react';
import { createPortal } from 'react-dom';
import { Check, Hash, Lock } from 'lucide-react';
import { Button, Segmented, TextField, cx } from './kit';
import { planLabel } from './planLabels';

const OPTIONS = [
  { mode: 'locked', icon: Lock, title: 'Locked', hint: (plan) => `${planLabel(plan)} people can\u2019t use it` },
  { mode: 'included', icon: Check, title: 'Included', hint: () => 'No limit, still counts toward the cost cap' },
  { mode: 'counted', icon: Hash, title: 'Counted', hint: () => 'A set number each week or month' },
];
const WIDTH = 320;
const GAP = 6;

/**
 * The small panel that opens under a limit cell (the design's PickerPlanLimit): pick Locked / Included / Counted,
 * and for Counted how many and per week or month. Nothing changes until Done; Cancel, Escape and a press outside
 * leave the limit as it was. `blockedModes` are the modes that cannot be chosen (Advanced chat while Chat is locked).
 * It is placed with fixed positioning from the button's box, so a table that scrolls sideways cannot clip it.
 */
export const PlanLimitPicker = ({ anchorRef, title, plan, lim, blockedModes = [], note, onDone, onCancel }) => {
  const [draft, setDraft] = useState(lim);
  const [pos, setPos] = useState(null);
  const panelRef = useRef(null);
  const titleId = useId();

  const place = () => {
    const anchor = anchorRef.current;
    const panel = panelRef.current;
    if (!anchor || !panel) return;
    const r = anchor.getBoundingClientRect();
    const width = Math.min(WIDTH, window.innerWidth - 16);
    const left = Math.max(8, Math.min(r.left, window.innerWidth - width - 8));
    const below = r.bottom + GAP;
    const tall = panel.offsetHeight;
    const top = below + tall > window.innerHeight - 8 && r.top - GAP - tall > 8 ? r.top - GAP - tall : below;
    setPos({ top, left, width });
  };

  useLayoutEffect(() => {
    place();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [draft.mode]);

  // Once the panel has its place (it is drawn invisible first, to be measured), move focus into it.
  const placed = pos !== null;
  useEffect(() => {
    if (placed) panelRef.current?.querySelector('[aria-checked="true"]')?.focus();
  }, [placed]);

  // Tab and Shift+Tab stay inside the panel while it is open.
  const trapTab = (e) => {
    if (e.key !== 'Tab') return;
    const items = [...panelRef.current.querySelectorAll('button:not([disabled]), input')];
    if (items.length === 0) return;
    const first = items[0];
    const last = items[items.length - 1];
    if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
    else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
  };

  useEffect(() => {
    const onResize = () => place();
    // A scroll anywhere else closes it (a scroll inside the panel does not), so it never floats over the wrong cell.
    // A scroll closes it, with two rules: it also closes once its cell is out of the visible area (under the sticky
    // top bar or off the screen), and the one exception is the "How many" box having focus (the phone keyboard
    // opening scrolls the page), where it is placed again instead.
    const onScroll = (e) => {
      if (panelRef.current?.contains(e.target)) return;
      const r = anchorRef.current?.getBoundingClientRect();
      const bar = document.querySelector('header.sticky')?.offsetHeight ?? 0;
      const cellVisible = !!r && r.bottom > bar && r.top < window.innerHeight;
      const typing = document.activeElement?.id === `${titleId}-quota`;
      if (typing && cellVisible) place();
      else onCancel();
    };
    const onKey = (e) => { if (e.key === 'Escape') { e.stopPropagation(); onCancel(); } };
    const onDown = (e) => {
      if (panelRef.current?.contains(e.target) || anchorRef.current?.contains(e.target)) return;
      onCancel();
    };
    window.addEventListener('resize', onResize);
    window.addEventListener('scroll', onScroll, true);
    document.addEventListener('keydown', onKey);
    document.addEventListener('mousedown', onDown);
    return () => {
      window.removeEventListener('resize', onResize);
      window.removeEventListener('scroll', onScroll, true);
      document.removeEventListener('keydown', onKey);
      document.removeEventListener('mousedown', onDown);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const counted = draft.mode === 'counted';
  const canDone = !counted || draft.quota !== '';

  return createPortal(
    <div
      ref={panelRef}
      role="dialog"
      data-popover=""
      aria-labelledby={titleId}
      onKeyDown={trapTab}
      style={pos ? { top: pos.top, left: pos.left, width: pos.width } : { top: 0, left: 0, width: WIDTH }}
      className={cx(
        'fixed z-[70] flex flex-col gap-1.5 p-2 rounded-2xl bg-card text-ink border border-line shadow-card box-border',
        !pos && 'opacity-0 pointer-events-none',
      )}
    >
      <div id={titleId} className="px-2 pt-1 text-xs font-bold text-muted">{title}</div>
      <div
        role="radiogroup"
        aria-label={title}
        className="flex flex-col gap-0.5"
        onKeyDown={(e) => {
          // Up / Down (and Left / Right) move to the next choice that can be picked, and pick it, like a radio group.
          const step = { ArrowDown: 1, ArrowRight: 1, ArrowUp: -1, ArrowLeft: -1 }[e.key];
          if (!step) return;
          const radios = [...e.currentTarget.querySelectorAll('[role="radio"]:not([disabled])')];
          const at = radios.indexOf(document.activeElement);
          if (at < 0) return;
          e.preventDefault();
          const next = radios[(at + step + radios.length) % radios.length];
          next.focus();
          next.click();
        }}
      >
        {OPTIONS.map((opt) => {
          const { mode, title: name, hint } = opt;
          const Icon = opt.icon;
          const on = draft.mode === mode;
          const blocked = blockedModes.includes(mode);
          return (
            <button
              key={mode}
              type="button"
              role="radio"
              aria-checked={on}
              disabled={blocked}
              onClick={() => setDraft((d) => ({ ...d, mode }))}
              className={cx(
                'flex items-center gap-3 px-2.5 py-2 rounded-xl border-0 text-left cursor-pointer transition-colors',
                'focus-visible:outline focus-visible:outline-2 focus-visible:outline-jade disabled:opacity-50 disabled:cursor-not-allowed',
                on ? 'bg-jade-container' : 'bg-transparent hover:bg-hover',
              )}
            >
              <span aria-hidden="true" className={cx('w-8 h-8 rounded-lg inline-flex items-center justify-center flex-shrink-0', on ? 'bg-card text-jade' : 'bg-page text-body')}>
                <Icon size={16} />
              </span>
              <span className="flex flex-col min-w-0">
                <b className={cx('text-sm', on ? 'text-jade' : 'text-ink')}>{name}</b>
                <span className="text-xs text-muted">{hint(plan)}</span>
              </span>
            </button>
          );
        })}
      </div>
      {note && <p className="m-0 px-2.5 text-xs text-gold">{note}</p>}
      {counted && (
        <div className="flex flex-wrap items-end gap-3 px-2.5 py-1">
          <TextField
            id={`${titleId}-quota`}
            label="How many"
            inputMode="numeric"
            maxLength={10}
            placeholder="0"
            value={draft.quota}
            className="!w-24"
            onChange={(e) => setDraft((d) => ({ ...d, quota: e.target.value.replace(/\D/g, '') }))}
          />
          <div className="flex flex-col gap-1.5">
            <span className="text-xs font-bold text-body">Per</span>
            <Segmented
              label="Per"
              value={draft.period}
              onChange={(period) => setDraft((d) => ({ ...d, period }))}
              options={[{ value: 'week', label: 'Week' }, { value: 'month', label: 'Month' }]}
            />
          </div>
        </div>
      )}
      <div className="flex justify-end gap-2 px-1 pb-1 pt-1">
        <Button size="sm" onClick={onCancel}>Cancel</Button>
        <Button size="sm" variant="primary" disabled={!canDone} onClick={() => onDone(draft)}>Done</Button>
      </div>
    </div>,
    document.body,
  );
};

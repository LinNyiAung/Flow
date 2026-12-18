import { describe, it, expect } from 'vitest';
import { statusOf, plansText, announcementMeta } from './announcementsShared';

const now = new Date('2026-12-18T05:00:00Z');   // 11:30 on 18 Dec in Yangon
const ann = (over) => ({ style: 'info', plans: ['free', 'plus', 'pro'], starts_at: '2026-12-10T00:00:00Z', ends_at: null, ...over });

describe('statusOf', () => {
  it('is live inside the window', () => expect(statusOf(ann({ ends_at: '2026-12-25T00:00:00Z' }), now)).toBe('live'));
  it('is scheduled before it starts', () => expect(statusOf(ann({ starts_at: '2026-12-21T00:00:00Z' }), now)).toBe('scheduled'));
  it('is ended after it ends', () => expect(statusOf(ann({ ends_at: '2026-12-11T00:00:00Z' }), now)).toBe('ended'));
});

describe('plansText', () => {
  it('says All plans for every plan', () => expect(plansText(['pro', 'free', 'plus'])).toBe('All plans'));
  it('lists a subset', () => expect(plansText(['plus', 'pro'])).toBe('Plus, Pro'));
  it('handles none', () => expect(plansText([])).toBe('No plans'));
});

describe('announcementMeta', () => {
  it('live with an end date', () => {
    expect(announcementMeta(ann({ ends_at: '2026-12-25T00:00:00Z' }), 'live', now)).toBe('Info \u00b7 All plans \u00b7 until 25 Dec');
  });
  it('live with no end', () => {
    expect(announcementMeta(ann(), 'live', now)).toBe('Info \u00b7 All plans \u00b7 no end');
  });
  it('scheduled shows the start in Yangon time', () => {
    expect(announcementMeta(ann({ style: 'warning', plans: ['pro'], starts_at: '2026-12-20T19:00:00Z' }), 'scheduled', now))
      .toBe('Warning \u00b7 Pro \u00b7 from 21 Dec, 1:30 AM');
  });
  it('ended', () => {
    expect(announcementMeta(ann({ ends_at: '2026-12-11T00:00:00Z' }), 'ended', now)).toBe('Info \u00b7 All plans \u00b7 ended 11 Dec');
  });
});

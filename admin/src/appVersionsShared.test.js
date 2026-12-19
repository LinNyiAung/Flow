import { describe, it, expect } from 'vitest';
import {
  compareVersions, platformSummary, filterByPlatform, platformLabel, releasedText, versionCounts,
} from './appVersionsShared';

const v = (version, platform, over = {}) => ({ version, platform, is_active: true, min_supported_version: null, ...over });

describe('compareVersions', () => {
  it('compares numbers, not text', () => {
    expect(compareVersions('2.10.0', '2.9.0')).toBeGreaterThan(0);
    expect(compareVersions('2.1', '2.1.0')).toBe(0);
  });
});

describe('platformSummary', () => {
  const list = [
    v('2.8.1', 'android', { min_supported_version: '2.6.0' }),
    v('2.8.0', 'ios', { min_supported_version: '2.5.0' }),
    v('2.6.0', 'all', { min_supported_version: '2.4.0' }),
    v('2.9.0', 'android', { is_active: false, min_supported_version: '2.8.0' }),
  ];
  it('uses the platform and All platforms, active only', () => {
    expect(platformSummary(list, 'android')).toEqual({ latest: '2.8.1', mustUpdateBelow: '2.6.0' });
    expect(platformSummary(list, 'ios')).toEqual({ latest: '2.8.0', mustUpdateBelow: '2.5.0' });
  });
  it('is undefined for nothing', () => {
    expect(platformSummary([], 'ios')).toEqual({ latest: undefined, mustUpdateBelow: undefined });
  });
});

describe('filterByPlatform', () => {
  const list = [v('1', 'android'), v('2', 'ios'), v('3', 'all')];
  it('keeps everything for ""', () => expect(filterByPlatform(list, '')).toHaveLength(3));
  it('keeps one platform', () => expect(filterByPlatform(list, 'ios').map((x) => x.version)).toEqual(['2']));
});

describe('labels and counts', () => {
  it('names platforms', () => {
    expect([platformLabel('android'), platformLabel('ios'), platformLabel('all')]).toEqual(['Android', 'iOS', 'All platforms']);
  });
  it('counts published and active', () => {
    expect(versionCounts([v('1', 'all'), v('2', 'all', { is_active: false })])).toBe('2 published \u00b7 1 active');
    expect(versionCounts([], true)).toBe('0+ published \u00b7 0 active');
  });
  it('writes Released', () => {
    const now = new Date('2026-12-18T05:00:00Z');
    expect(releasedText('2026-12-18T01:00:00Z', now)).toBe('Today');
    expect(releasedText('2026-12-12T01:00:00Z', now)).toBe('12 Dec 2026');
    expect(releasedText(null, now)).toBe('\u2014');
  });
});

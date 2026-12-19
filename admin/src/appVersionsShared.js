import { fmtDay, fmtRelativeDay } from './yangonTime';

/** Numeric dotted-version compare (2.10.0 > 2.1.0). Non-numeric parts compare as 0. */
export const compareVersions = (a, b) => {
  const pa = String(a).split('.').map((n) => parseInt(n, 10) || 0);
  const pb = String(b).split('.').map((n) => parseInt(n, 10) || 0);
  for (let i = 0; i < Math.max(pa.length, pb.length); i += 1) {
    const d = (pa[i] || 0) - (pb[i] || 0);
    if (d !== 0) return d;
  }
  return 0;
};

/** The highest of some version strings (undefined for none). */
const highest = (list) => [...list].sort(compareVersions).pop();

// Note: the page loads the newest 50 versions at first, and the platform cards and counts use what is loaded.
/**
 * What the app does for one platform: it looks at the active versions for that platform and for "All platforms".
 * `latest` is the highest of them, `mustUpdateBelow` the highest minimum among them (undefined when none).
 */
export const platformSummary = (versions, platform) => {
  const mine = versions.filter((v) => v.is_active && (v.platform === platform || v.platform === 'all'));
  return {
    latest: highest(mine.map((v) => v.version)),
    mustUpdateBelow: highest(mine.filter((v) => v.min_supported_version).map((v) => v.min_supported_version)),
  };
};

/** The versions to list for the All / Android / iOS control ('' = all). */
export const filterByPlatform = (versions, platform) => (platform ? versions.filter((v) => v.platform === platform) : versions);

export const platformLabel = (p) => (p === 'android' ? 'Android' : p === 'ios' ? 'iOS' : 'All platforms');

/** "Today" for today, otherwise the full day ("12 Dec 2026"), in Yangon time; "—" when unknown. */
export const releasedText = (iso, now = new Date()) => (fmtRelativeDay(iso, now) === 'Today' ? 'Today' : fmtDay(iso));

/** "6 published · 5 active" (a "+" after the first number while more are still to load). */
export const versionCounts = (versions, hasMore = false) => (
  `${versions.length}${hasMore ? '+' : ''} published \u00b7 ${versions.filter((v) => v.is_active).length} active`
);

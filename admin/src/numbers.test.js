import { describe, expect, it } from 'vitest';
import { fmtCount, fmtUsd, fmtUsdExact } from './numbers';

describe('fmtCount', () => {
  it('counts with thousands separators and never prints NaN', () => {
    expect(fmtCount(12480)).toBe('12,480');
    expect(fmtCount(undefined)).toBe('0');
    expect(fmtCount(null)).toBe('0');
    expect(fmtCount('abc')).toBe('0');
  });
});

describe('fmtUsd', () => {
  it('writes two decimals, and four for a tiny non-zero amount', () => {
    expect(fmtUsd(186.4)).toBe('$186.40');
    expect(fmtUsd(1234.5)).toBe('$1,234.50');
    expect(fmtUsd(0.5)).toBe('$0.50');
    expect(fmtUsd(0)).toBe('$0.00');
    expect(fmtUsd(0.0042)).toBe('$0.0042');
  });
  it('copes with rubbish', () => {
    expect(fmtUsd(undefined)).toBe('$0.00');
    expect(fmtUsd('abc')).toBe('$0.00');
  });
});

describe('fmtUsdExact', () => {
  it('keeps the decimals it is given', () => {
    expect(fmtUsdExact(0.5)).toBe('$0.5000');
    expect(fmtUsdExact(1234.5)).toBe('$1,234.5000');
    expect(fmtUsdExact(0.0000421, 6)).toBe('$0.000042');
    expect(fmtUsdExact(undefined)).toBe('$0.0000');
  });
});

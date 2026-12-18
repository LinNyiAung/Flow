import { describe, expect, it } from 'vitest';
import { categoryLabel, fmtAverage } from './feedbackShared';

describe('categoryLabel', () => {
  it('uses the design words', () => {
    expect(categoryLabel('bug')).toBe('Bug');
    expect(categoryLabel('feature_request')).toBe('Feature request');
    expect(categoryLabel('usability')).toBe('Usability');
    expect(categoryLabel('general')).toBe('General');
  });
  it('reads an unknown kind as plain words', () => {
    expect(categoryLabel('wish_list')).toBe('Wish list');
    expect(categoryLabel(null)).toBe('');
  });
});

describe('fmtAverage', () => {
  it('writes one decimal', () => {
    expect(fmtAverage(4.25)).toBe('4.3');
    expect(fmtAverage(5)).toBe('5.0');
  });
  it('shows a dash when there is no number', () => {
    expect(fmtAverage(undefined)).toBe('\u2013');
    expect(fmtAverage(NaN)).toBe('\u2013');
    expect(fmtAverage(0)).toBe('\u2013');
    expect(fmtAverage(null)).toBe('\u2013');
  });
});

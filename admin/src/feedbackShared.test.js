import { describe, expect, it } from 'vitest';
import {
  AFTER_OPTIONS, STATUS_FILTERS, STATUS_OPTIONS, bulkResultText, bulkSummary, categoryLabel, fmtAverage, replyCounter,
  replyIntro, replyProblem, statusLabel, statusTone,
} from './feedbackShared';

describe('statuses', () => {
  it('has the four statuses in order', () => {
    expect(STATUS_OPTIONS.map((o) => o.value)).toEqual(['pending', 'waiting', 'reviewed', 'resolved']);
    expect(STATUS_OPTIONS.find((o) => o.value === 'waiting').label).toBe('Waiting on user');
  });
  it('words the filter for pending as Waiting for review', () => {
    expect(STATUS_FILTERS.find((o) => o.value === 'pending').label).toBe('Waiting for review');
    expect(STATUS_FILTERS[0]).toEqual({ value: '', label: 'All statuses' });
    expect(STATUS_FILTERS.map((o) => o.value)).toEqual(['', 'pending', 'waiting', 'reviewed', 'resolved']);
  });
  it('gives each status a tone and a label', () => {
    expect(statusTone('pending')).toBe('gold');
    expect(statusTone('waiting')).toBe('blue');
    expect(statusTone('reviewed')).toBe('grey');
    expect(statusTone('resolved')).toBe('jade');
    expect(statusTone('other')).toBe('gold');
    expect(statusLabel('waiting')).toBe('Waiting on user');
    expect(statusLabel('resolved')).toBe('Resolved');
  });
});

describe('reply helpers', () => {
  it('counts characters', () => {
    expect(replyCounter('a'.repeat(91))).toBe('91 of 300 characters');
    expect(replyCounter('')).toBe('0 of 300 characters');
  });
  it('names the problem with a reply', () => {
    expect(replyProblem('  ')).toBe('Write a reply');
    expect(replyProblem('a'.repeat(301))).toBe('At most 300 characters');
    expect(replyProblem('a'.repeat(300))).toBeNull();
    expect(replyProblem('Thank you')).toBeNull();
  });
  it('says what happens after sending', () => {
    expect(replyIntro('reviewed')).toBe('Goes to their app inbox and phone. The feedback is marked Reviewed.');
    expect(replyIntro('resolved').endsWith('marked Resolved.')).toBe(true);
    expect(replyIntro('waiting')).toBe('Goes to their app inbox and phone. The feedback is marked Waiting on user.');
    expect(AFTER_OPTIONS.map((o) => o.value)).toEqual(['reviewed', 'waiting', 'resolved']);
  });
});

describe('bulk text', () => {
  it('counts the selection', () => {
    expect(bulkSummary(2)).toBe('2 selected');
  });
  it('says who could not be changed and why', () => {
    expect(bulkResultText(['a', 'b', 'c'], [{ id: 'x', reason: 'not_found', message: 'Person not found' }]))
      .toBe('Updated 3. 1 could not be changed: Person not found.');
    expect(bulkResultText(['a'], [])).toBe('Updated 1.');
    expect(bulkResultText([], [{ id: 'x', reason: 'not_found', message: 'Feedback not found' }]))
      .toBe('Nothing was changed. 1 could not be changed: Feedback not found.');
    expect(bulkResultText(['a'], [
      { id: 'x', message: 'Feedback not found' }, { id: 'y', message: 'Feedback not found' }, { id: 'z', message: 'Other' },
    ])).toBe('Updated 1. 3 could not be changed: Feedback not found; Other.');
  });
});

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

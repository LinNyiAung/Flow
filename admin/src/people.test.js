import { describe, expect, it } from 'vitest';
import { emailInitials, initials, personInitials } from './people';

describe('initials', () => {
  it('uses the first letters of the first two words', () => {
    expect(initials('Lin Nyi Aung')).toBe('LN');
    expect(initials('su myat')).toBe('SM');
  });
  it('uses two letters of a single word', () => {
    expect(initials('  Htet  ')).toBe('HT');
    expect(initials('Su')).toBe('SU');
    expect(initials('A')).toBe('A');
  });
  it('gives ? for nothing', () => {
    expect(initials('')).toBe('?');
    expect(initials('   ')).toBe('?');
    expect(initials(null)).toBe('?');
    expect(initials(undefined)).toBe('?');
  });
  it('never splits a character in half', () => {
    expect(initials('\u{1F600}x y')).toBe('\u{1F600}Y');
  });
});

describe('emailInitials', () => {
  it('uses the words of the part before the @', () => {
    expect(emailInitials('lin.nyi@x.com')).toBe('LN');
    expect(emailInitials('su_myat@x.com')).toBe('SM');
  });
  it('uses two letters of a single word', () => expect(emailInitials('lin@x.com')).toBe('LI'));
  it('gives ? for nothing', () => {
    expect(emailInitials('')).toBe('?');
    expect(emailInitials(null)).toBe('?');
    expect(emailInitials('@x.com')).toBe('?');
  });
});

describe('personInitials', () => {
  it('prefers the name', () => expect(personInitials('Aye Chan', 'zz@x.com')).toBe('AC'));
  it('falls back to the email when there is no name', () => {
    expect(personInitials('', 'lin.nyi@x.com')).toBe('LN');
    expect(personInitials(null, 'lin@x.com')).toBe('LI');
    expect(personInitials('  ', null)).toBe('?');
  });
});

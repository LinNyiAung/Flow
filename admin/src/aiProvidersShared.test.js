import { describe, expect, it } from 'vitest';
import { effectiveChain, failingBanners, joinNames, mainCount, mainCountText } from './aiProvidersShared';

const label = (id) => ({ openai: 'OpenAI', gemini: 'Gemini' }[id] || id);
const features = [
  { key: 'chat', label: 'Chat', effective: { main: { provider: 'gemini', model: 'g' }, backups: null }, default_chain: [{ provider: 'openai', model: 'o' }] },
  { key: 'voice', label: 'Voice', effective: { main: { provider: 'gemini', model: 'g' }, backups: [] }, default_chain: [] },
  { key: 'photos', label: 'Receipt photos', effective: { main: { provider: 'openai', model: 'o' }, backups: [{ provider: 'gemini', model: 'g' }] }, default_chain: [] },
];

describe('mainCount / mainCountText', () => {
  it('counts the features a provider is the main for', () => {
    expect(mainCount(features, 'gemini').map((f) => f.key)).toEqual(['chat', 'voice']);
    expect(mainCount(features, 'claude')).toEqual([]);
    expect(mainCount(undefined, 'gemini')).toEqual([]);
  });
  it('words zero, one and many', () => {
    expect(mainCountText([])).toBe('Not the main for any feature');
    expect(mainCountText([1])).toBe('Main for 1 feature');
    expect(mainCountText([1, 2])).toBe('Main for 2 features');
  });
});

describe('joinNames', () => {
  it('joins with commas and "and"', () => {
    expect(joinNames([])).toBe('');
    expect(joinNames(['Chat'])).toBe('Chat');
    expect(joinNames(['Chat', 'Voice'])).toBe('Chat and Voice');
    expect(joinNames(['A', 'B', 'C'])).toBe('A, B and C');
  });
});

describe('failingBanners', () => {
  const providers = [{ id: 'openai' }, { id: 'gemini' }, { id: 'claude' }];
  it('makes one banner per failing provider and none when all are fine', () => {
    expect(failingBanners(providers, { openai: { state: 'working' }, gemini: { state: 'cooling' } }, features, label)).toEqual([]);
    const out = failingBanners(providers, { gemini: { state: 'failing' } }, features, label);
    expect(out).toHaveLength(1);
    expect(out[0].name).toBe('Gemini');
    expect(out[0].text).toBe('Chat and Voice use it as the main provider; their backups answer instead where they have any.');
  });
  it('says so when no feature uses the failing provider as main', () => {
    const out = failingBanners(providers, { claude: { state: 'failing' } }, features, label);
    expect(out[0].text).toBe('No feature uses it as its main provider.');
  });
  it('uses the singular for one feature', () => {
    const out = failingBanners(providers, { openai: { state: 'failing' } }, features, label);
    expect(out[0].text).toMatch(/^Receipt photos uses it/);
  });
  it('copes with no status at all', () => {
    expect(failingBanners(providers, undefined, features, label)).toEqual([]);
  });
});

describe('effectiveChain', () => {
  it('uses the default chain when the feature has no custom backups', () => {
    expect(effectiveChain(features[0])).toEqual({ backups: [{ provider: 'openai', model: 'o' }], isDefault: true });
  });
  it('uses the feature\'s own list, including an empty one', () => {
    expect(effectiveChain(features[1])).toEqual({ backups: [], isDefault: false });
    expect(effectiveChain(features[2]).backups).toHaveLength(1);
  });
});

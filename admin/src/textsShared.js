/** Does a text match the search words (key, defaults and edits, in either language)? An empty search matches all. */
export const matches = (item, q) => {
  if (!q) return true;
  const hay = [
    item.key, item.default.en, item.default.my,
    item.override?.en?.text, item.override?.my?.text,
  ].filter(Boolean).join('\n').toLowerCase();
  return hay.includes(q);
};

/** Has the text been edited in either language? */
export const isChanged = (item) => !!(item.override?.en || item.override?.my);

/** Group texts by their area, keeping the order they come in: [{ name, items }]. */
export const groupByArea = (items) => {
  const out = [];
  for (const t of items) {
    let g = out.find((a) => a.name === t.area);
    if (!g) { g = { name: t.area, items: [] }; out.push(g); }
    g.items.push(t);
  }
  return out;
};

/** "13 texts · 2 changed" (singular "1 text"; the changed count always shows, even at 0). */
export const areaSubtitle = (items) => {
  const changed = items.filter(isChanged).length;
  return `${items.length} ${items.length === 1 ? 'text' : 'texts'} \u00b7 ${changed} changed`;
};

/** "Save 1 change" / "Save 3 changes"; "Save changes" when nothing is waiting. */
export const saveLabel = (n) => (n > 0 ? `Save ${n} ${n === 1 ? 'change' : 'changes'}` : 'Save changes');

/** Which area to show: the picked one if it is still listed, otherwise the first (undefined when none). */
export const pickArea = (areas, picked) => (areas.find((a) => a.name === picked) ?? areas[0]);

/** The id a language editor registers under (also its textarea id). */
export const editorId = (textKey, lang) => `text-${textKey}-${lang}`;

/** Two small words for the Reset question: "English", "Myanmar" or "English and Myanmar". */
export const languagesText = (langs) => langs.map((l) => (l === 'en' ? 'English' : 'Myanmar')).join(' and ');

// A lazy page whose file is gone (a deploy replaced the hashed files while the panel was open) fails to load with one
// of these messages, depending on the browser. Only a page reload fixes it.
const PATTERNS = [
  /failed to fetch dynamically imported module/i,   // Chrome, Edge
  /importing a module script failed/i,              // Safari
  /error loading dynamically imported module/i,     // Firefox
  /loading (css )?chunk [\w-]+ failed/i,            // webpack-style
];

/** Whether an error means a page file could not be loaded (so "Reload page" is the right answer, not "Try again"). */
export const isChunkLoadError = (error) => {
  if (!error) return false;
  if (error.name === 'ChunkLoadError') return true;
  const text = String(error.message ?? error);
  return PATTERNS.some((p) => p.test(text));
};

import { sources, type SourceKind, type SourceScope, type SourceSearch } from "$api";

/** First pages of recent download-source searches, so switching sources (or Back) doesn't search again. */
const CACHE_MS = 5 * 60_000;
const cache = new Map<string, { at: number; result: Promise<SourceSearch> }>();

export function cacheKey(source: string, q: string, kind: SourceKind, scope: SourceScope) {
  return JSON.stringify([source, q, kind, scope]);
}

export function cachedSearch(
  source: string,
  q: string,
  kind: SourceKind,
  scope: SourceScope,
  fetch?: typeof globalThis.fetch,
): Promise<SourceSearch> {
  const key = cacheKey(source, q, kind, scope);
  const now = Date.now();
  for (const [k, v] of cache) if (now - v.at > CACHE_MS) cache.delete(k);
  const hit = cache.get(key);
  if (hit) return hit.result;
  const result = sources.search(source, q, kind, 1, scope, fetch ? { fetch } : {});
  cache.set(key, { at: now, result });
  // Failures aren't remembered: the next visit asks again.
  result.catch(() => {
    if (cache.get(key)?.result === result) cache.delete(key);
  });
  return result;
}

/** Keep the pages loaded with "More" too, so coming back shows them. */
export function rememberMore(key: string, result: SourceSearch) {
  const hit = cache.get(key);
  if (hit) hit.result = Promise.resolve(result);
}

export function clearSourceSearchCache() {
  cache.clear();
}

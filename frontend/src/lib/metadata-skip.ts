// #649: fields the user last left unticked in Fetch metadata (the cover, say) start
// unticked next time. Kept in this browser only.

export const SKIP_KEY = 'cwa.metadata.skipFields';

export function loadSkipped(): Set<string> {
	try {
		const raw = typeof localStorage === 'undefined' ? null : localStorage.getItem(SKIP_KEY);
		const list: unknown = raw ? JSON.parse(raw) : [];
		return new Set(Array.isArray(list) ? list.filter((k): k is string => typeof k === 'string') : []);
	} catch {
		return new Set();
	}
}

/** The skipped set after the user ticks (`on`) or unticks a field; saved when storage allows. */
export function rememberTick(skipped: Set<string>, key: string, on: boolean): Set<string> {
	const next = new Set(skipped);
	if (on) next.delete(key);
	else next.add(key);
	try {
		localStorage.setItem(SKIP_KEY, JSON.stringify([...next]));
	} catch {
		/* private mode: remember for this page only */
	}
	return next;
}

/** Ticked on this search: the user's own choice for this result, else the remembered default. */
export function isTicked(own: boolean | undefined, skipped: Set<string>, key: string): boolean {
	return own === undefined ? !skipped.has(key) : !own;
}

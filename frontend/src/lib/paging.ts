/** Page number from ?page=, at least 1. */
export function pageFrom(url: URL): number {
	const page = Number(url.searchParams.get('page'));
	return Number.isInteger(page) && page > 1 ? page : 1;
}

/** ?sort= when it is one of `allowed`, else undefined so the server picks its default. */
export function sortFrom<T extends string>(url: URL, allowed: readonly T[]): T | undefined {
	const sort = url.searchParams.get('sort');
	const known = allowed as readonly string[];
	// Lists that sort by rating take the library's numeric custom columns too.
	const column = known.includes('ratingdesc') && /^cc\d{1,9}(asc|desc)$/.test(sort ?? '');
	return sort && (column || known.includes(sort)) ? (sort as T) : undefined;
}

/** The current URL with some query parameters replaced (null removes one). */
export function withParams(url: URL, changes: Record<string, string | number | null>): string {
	const next = new URL(url);
	for (const [key, value] of Object.entries(changes)) {
		if (value === null || value === '') next.searchParams.delete(key);
		else next.searchParams.set(key, String(value));
	}
	return `${next.pathname}${next.search}`;
}

/** ?next= target after login: only paths on this server, never another site. The browser drops
 * tabs and line breaks from an address and reads \ as /, so they could hide a second slash. */
export function safeNext(value: string | null, appBase: string): string {
	const home = `${appBase}/`;
	if (!value || !value.startsWith(home) || value.startsWith('//') || /[\\\u0000-\u001f]/.test(value)) return home;
	return value;
}

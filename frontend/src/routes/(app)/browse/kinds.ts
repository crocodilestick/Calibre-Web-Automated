import { error } from '@sveltejs/kit';
import type { BrowseKind } from '$api';
import { plural } from '$lib/i18n';

export interface KindInfo {
	/** Plural label for the list page. */
	label: string;
	/** Singular label for one entry's page. */
	singular: string;
	/** "12 authors", for the list page. */
	count: (n: number) => string;
	/** Lists of names that get letter groups and a jump bar when long. */
	alphabetical: boolean;
}

export const KINDS: Record<BrowseKind, KindInfo> = {
	authors: { label: 'Authors', singular: 'Author', count: (n) => plural(n, 'author'), alphabetical: true },
	series: { label: 'Series', singular: 'Series', count: (n) => plural(n, 'series', 'series'), alphabetical: true },
	tags: { label: 'Tags', singular: 'Tag', count: (n) => plural(n, 'tag'), alphabetical: true },
	publishers: { label: 'Publishers', singular: 'Publisher', count: (n) => plural(n, 'publisher'), alphabetical: true },
	languages: { label: 'Languages', singular: 'Language', count: (n) => plural(n, 'language'), alphabetical: false },
	ratings: { label: 'Ratings', singular: 'Rating', count: (n) => plural(n, 'rating'), alphabetical: false },
	formats: { label: 'Formats', singular: 'Format', count: (n) => plural(n, 'format'), alphabetical: false }
};

/** The route's [kind] as a BrowseKind, or a 404. */
export function kindFrom(param: string): BrowseKind {
	if (!Object.hasOwn(KINDS, param)) error(404, { message: 'Unknown browse category' });
	return param as BrowseKind;
}

/** The "None" bucket: id -1, or "none" for languages. */
export function isNone(id: number | string): boolean {
	const value = String(id).toLowerCase();
	return value === '-1' || value === 'none';
}

/** Calibre's 0-10 rating from a ratings entry name like "4.5★". */
export function ratingFromName(name: string): number | null {
	const value = parseFloat(name);
	return Number.isFinite(value) ? value * 2 : null;
}

export { plural } from '$lib/i18n';

// Unsaved fields on the book edit page: what each one held before, in a few words,
// for the struck-through "Was" line under it (components/book/PendingField.svelte).
import { htmlText } from '../html-text';

export interface FormValues {
	title: string;
	title_sort: string;
	author_sort: string;
	authors: string[];
	series: string;
	series_index: string;
	tags: string[];
	publisher: string;
	languages: string[];
	rating: number;
	pubdate: string;
	description: string;
	identifiers: { type: string; val: string }[];
}

export type FieldKey = keyof FormValues;

/** Top-to-bottom order of the form, so fields settle one after another on save. */
export const FIELD_ORDER: FieldKey[] = [
	'title', 'authors', 'title_sort', 'author_sort', 'series', 'series_index', 'tags',
	'publisher', 'pubdate', 'languages', 'rating', 'description', 'identifiers'
];

const clip = (t: string, n = 80) => (t.length > n ? t.slice(0, n - 1).trimEnd() + '…' : t);

export function wasText(key: FieldKey, v: FormValues): string {
	switch (key) {
		case 'authors':
		case 'tags':
		case 'languages':
			return v[key].length ? clip(v[key].join(', ')) : 'none';
		case 'rating':
			return v.rating ? `${v.rating / 2} ${v.rating === 2 ? 'star' : 'stars'}` : 'none';
		case 'description':
			return clip(htmlText(v.description)) || 'empty';
		case 'identifiers':
			return v.identifiers.length ? clip(v.identifiers.map((i) => `${i.type}: ${i.val}`).join(', ')) : 'none';
		default:
			return clip(v[key]) || 'empty';
	}
}

/** Seconds each saved field waits before it settles: in form order, after the cover lands. */
export function landDelays(saved: Iterable<string>, coverToo: boolean): Map<string, number> {
	const set = new Set(saved);
	const start = coverToo ? 0.5 : 0;
	const out = new Map<string, number>();
	let i = 0;
	for (const k of FIELD_ORDER) if (set.delete(k)) out.set(k, start + 0.07 * i++);
	for (const k of set) out.set(k, start + 0.07 * i++); // custom columns, below the rest
	return out;
}

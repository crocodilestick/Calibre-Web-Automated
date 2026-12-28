import type { FetchedChange, FetchedField, FetchedValue } from '$lib/api/metadata';
import { formatDate, seriesIndex } from '$lib/format';

export const FIELD_LABEL: Record<FetchedField, string> = {
	title: 'Title',
	authors: 'Authors',
	description: 'Description',
	cover: 'Cover',
	publisher: 'Publisher',
	published_date: 'Published',
	series: 'Series',
	tags: 'Tags',
	rating: 'Rating',
	identifiers: 'Identifiers'
};

/** "A", "A and B", "A, B and C". */
export function nameList(names: string[]): string {
	return names.length < 2 ? (names[0] ?? '') : `${names.slice(0, -1).join(', ')} and ${names[names.length - 1]}`;
}

/** Text of a provider's HTML description. Parsed as an inert document: nothing in it runs or loads. */
function plain(html: string): string {
	const text = new DOMParser().parseFromString(html.replace(/<(?=\/|br|p|div|li)/gi, ' <'), 'text/html').body.textContent;
	return (text ?? '').replace(/\s+/g, ' ').trim();
}

function show(field: FetchedField, value: FetchedValue): string {
	if (value === null || value === '' || value === false) return '';
	switch (field) {
		case 'authors':
		case 'tags':
			return (value as string[]).join(field === 'authors' ? ' & ' : ', ');
		case 'series': {
			const series = value as { name: string; index: string };
			return `${series.name}${series.index ? ` · Book ${seriesIndex(Number(series.index))}` : ''}`;
		}
		case 'rating':
			return `${Number(value) / 2} of 5 stars`;
		case 'published_date':
			return formatDate(String(value));
		case 'description':
			return plain(String(value));
		default:
			return String(value);
	}
}

/** What a fetch wrote, and what it replaced ("" when the field was empty). Tags and
 *  identifiers are added to what's there, so only the new ones are named. */
export function changeText({ field, old, new: now }: Pick<FetchedChange, 'field' | 'old' | 'new'>): { now: string; before: string } {
	if (field === 'cover') return { now: old ? 'New cover' : 'Cover added', before: '' };
	if (field === 'tags') {
		const had = new Set(old as string[]);
		return { now: (now as string[]).filter((t) => !had.has(t)).join(', '), before: '' };
	}
	if (field === 'identifiers') {
		const had = old as Record<string, string>;
		const added = Object.entries(now as Record<string, string>).filter(([type, value]) => had[type] !== value);
		const text = added.map(([type, value]) => `${type}: ${value}`).join(', ');
		const gone = Object.keys(had).filter((type) => !(type in (now as Record<string, string>)));
		return { now: [text, gone.length ? `Removed ${gone.join(', ')}` : ''].filter(Boolean).join('. '), before: '' };
	}
	// A repair can empty a field.
	return { now: show(field, now) || 'Emptied', before: show(field, old) };
}

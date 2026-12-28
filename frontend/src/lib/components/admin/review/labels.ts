import type { ReviewFlag, ReviewItem, ReviewValue } from '$api';
import { nameList } from '$lib/fetched-metadata';
import { seriesIndex } from '$lib/format';

export const FLAG_LABELS: Record<ReviewFlag, string> = {
	weak_match: 'Weak match',
	no_match: 'No match',
	possible_duplicate: 'Possible duplicate',
	missing_basics: 'Missing basics',
	no_cover: 'No cover'
};

export const FIELD_LABELS: Record<string, string> = {
	cover: 'Cover',
	title: 'Title',
	authors: 'Authors',
	series: 'Series',
	publisher: 'Publisher',
	published_date: 'Published',
	tags: 'Tags',
	rating: 'Rating',
	identifiers: 'Identifiers',
	description: 'Description'
};

/** A field's value as one line of text; '' when the book has none. */
export function valueText(name: string, value: ReviewValue): string {
	if (value === null || value === undefined || value === '') return '';
	if (Array.isArray(value)) return value.join(', ');
	if (name === 'rating') return `${Number(value) / 2} of 5 stars`;
	if (typeof value === 'object') {
		if (name === 'series') return `${value.name} #${seriesIndex(Number(value.index))}`;
		return Object.entries(value).map(([type, id]) => `${type}: ${id}`).join(', ');
	}
	return String(value);
}

export function sourceText(item: ReviewItem): string {
	const by = item.sent_by;
	if (item.source === 'upload') return by ? `Uploaded by ${by}` : 'Uploaded';
	if (item.source === 'request') return by ? `Requested by ${by}` : 'Requested';
	return by ? `Ingest folder, ${by}` : 'Ingest folder';
}

const HOW: Record<string, string> = {
	isbn: 'matched by ISBN',
	title_author: 'matched by title and author',
	title: 'matched by title alone, with no author to confirm it',
	subtitle: 'matched by the main title, but the subtitles differ'
};
const WHY_NOT: Record<string, string> = {
	title: 'the title is not the same',
	subtitle: 'the subtitles differ',
	author: 'the author is different',
	language: 'it is in another language',
	volume: 'it is another volume',
	about_the_book: 'it is a book about this one'
};

/** How the metadata fetch went, in one or two sentences; '' when it never ran. */
export function matchText(match: ReviewItem['match'], fetching = false): string {
	if (fetching) return 'Still looking for metadata. What it finds is added on its own, even if you approve now.';
	if (!match) return '';
	const from = nameList(match.providers);
	const how = HOW[match.reason ?? ''];
	switch (match.state) {
		case 'applied':
			return match.reason === 'chosen' ? `Using the ${from} result an admin picked.` : `Filled in by ${from}${how ? `, ${how}` : ''}.`;
		case 'nothing_new':
			return from ? `Found by ${from}${how ? `, ${how}` : ''}. It had nothing to add.` : 'Nothing was missing that a metadata source could add.';
		case 'no_answer':
			return 'No metadata source gave an answer, so nothing was changed.';
		case 'skipped':
			return 'Left alone, because its description has the “skip this book” text from the Metadata settings.';
	}
	const c = match.closest;
	if (!c) return 'No metadata source knew this book, so nothing was changed.';
	const by = c.authors.length ? ` by ${c.authors.join(', ')}` : '';
	// An unsure result with the same title only lacks an author to compare.
	const why = match.state === 'unsure' && c.reason === 'title' ? 'there is no author to confirm it' : WHY_NOT[c.reason ?? ''];
	return `Nothing was changed. The closest result was “${c.title}”${by} (${c.provider})${why ? `, but ${why}` : ''}.`;
}

/** The Hardcover lookup's note on a candidate, such as "Different author: Possible match: title exact
 *  match (1.00), some authors match (0.20)", without its scores: what speaks against it, and what fits. */
export function matchNotes(reason: string | null): { warning: string; notes: string } {
	const parts = (reason ?? '').replace(/ \(\d\.\d+\)/g, '').split(': ');
	const facts = parts.pop() ?? '';
	const known = parts.filter((p) => !/^(excellent|good|possible) match$|^(high|low) confidence$/i.test(p));
	const sameIsbn = known[0] === 'Same ISBN, but';
	const also = known.length > 0 && known[0].startsWith('Also titled ');
	const warning = sameIsbn ? facts : also ? '' : known.join(': ');
	const notes = sameIsbn
		? ['same ISBN']
		: facts
				.split(', ')
				.filter((f) => f && f !== 'title partial match' && !(f === 'some authors match' && /author/i.test(warning)))
				.map((f) => NOTES[f] ?? f.replace(/^series position ([\d.]+) matches$/, 'same series number'));
	if (also) notes.unshift(known.join(': '));
	return { warning: upper(warning), notes: upper([...new Set(notes)].join(', ')) };
}
const upper = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);
const NOTES: Record<string, string> = {
	'ISBN exact match': 'same ISBN',
	'title exact match': 'same title',
	'title close match': 'similar title',
	'all authors match': 'same author',
	'some authors match': 'similar author',
	'series match': 'same series',
	'publisher match': 'same publisher',
	'year match': 'around the same year'
};

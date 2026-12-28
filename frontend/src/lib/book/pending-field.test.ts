import { describe, expect, it } from 'vitest';
import { FIELD_ORDER, landDelays, wasText, type FormValues } from './pending-field';

const v: FormValues = {
	title: 'Quiet Tide', title_sort: '', author_sort: 'Halloran, M.', authors: ['M. Halloran', 'A. Reed'],
	series: '', series_index: '', tags: [], publisher: 'Unknown', languages: ['eng'], rating: 7,
	pubdate: '2019-03-12', description: '<p>A keeper&nbsp;finds <b>a letter</b>.</p>',
	identifiers: [{ type: 'isbn', val: '978' }]
};

describe('wasText', () => {
	it('shows text values, or empty', () => {
		expect(wasText('title', v)).toBe('Quiet Tide');
		expect(wasText('series', v)).toBe('empty');
	});
	it('joins lists, or none', () => {
		expect(wasText('authors', v)).toBe('M. Halloran, A. Reed');
		expect(wasText('tags', v)).toBe('none');
	});
	it('reads ratings as stars', () => {
		expect(wasText('rating', v)).toBe('3.5 stars');
		expect(wasText('rating', { ...v, rating: 2 })).toBe('1 star');
		expect(wasText('rating', { ...v, rating: 0 })).toBe('none');
	});
	it('strips HTML from the description and clips it', () => {
		expect(wasText('description', v)).toBe('A keeper finds a letter .');
		expect(wasText('description', { ...v, description: 'x'.repeat(200) })).toHaveLength(80);
	});
	it('lists identifiers', () => {
		expect(wasText('identifiers', v)).toBe('isbn: 978');
	});
});

describe('landDelays', () => {
	it('staggers saved fields in form order, after the cover', () => {
		const d = landDelays(['publisher', 'title'], true);
		expect([...d.keys()]).toEqual(['title', 'publisher']);
		expect(d.get('title')).toBe(0.5);
		expect(d.get('publisher')).toBeCloseTo(0.57);
	});
	it('starts at once without a cover', () => {
		expect(landDelays(['tags'], false).get('tags')).toBe(0);
	});
	it('knows every form field', () => {
		expect(new Set(FIELD_ORDER).size).toBe(13);
	});
});

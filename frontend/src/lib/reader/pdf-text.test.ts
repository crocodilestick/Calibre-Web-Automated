import { describe, expect, it } from 'vitest';
import { findWords, flowing, joinBoxes, piecesOf, readPlace, sameWords, wordsIn, writePlace } from './pdf-text';

// "The first line" / "goes on be-" / "yond it."
const page = { text: 'The first linegoes on be-yond it.', breaks: [14, 25, 33] };

describe('places in a PDF', () => {
	it('reads what it writes', () => {
		for (const place of [{ first: 3, start: 9, last: 3, end: 20 }, { first: 3, start: 900, last: 4, end: 7 }])
			expect(readPlace(writePlace(place))).toEqual(place);
		expect(writePlace({ first: 3, start: 9, last: 3, end: 20 })).toBe('page:3:9-20');
		expect(readPlace('page:3')).toBeNull();
		expect(readPlace('epubcfi(/6/4!/4/2:1)')).toBeNull();
		expect(readPlace(null)).toBeNull();
	});
});

describe('words of a page', () => {
	it('runs lines on and mends words cut by one', () => {
		expect(wordsIn(page, 0, 33)).toBe('The first line goes on beyond it.');
		expect(wordsIn(page, 4, 14)).toBe('first line');
		expect(flowing('well-known')).toBe('well-known');
		expect(flowing('Anglo-\nSaxon')).toBe('Anglo- Saxon');
		expect(flowing('of\ufb01ce')).toBe('office');
	});

	it('ends a word at a line’s end', () => {
		const words = piecesOf(page).map(([a, b]) => page.text.slice(a, b));
		expect(words).toContain('line');
		expect(words).toContain('goes');
		expect(words.join('')).toBe(page.text.replace(/\s/g, ''));
	});

	it('finds a highlight again however the lines are broken', () => {
		expect(findWords(page.text, 'first line goes on beyond')).toEqual([4, 29]);
		expect(findWords('an of\ufb01ce', 'office')).toEqual([3, 8]);
		expect(findWords(page.text, 'third line')).toBeNull();
		expect(findWords(page.text, ' - ')).toBeNull();
		expect(sameWords('be-yond', 'beyond')).toBe(true);
		expect(sameWords('beyond', 'behind')).toBe(false);
	});
});

describe('boxes around words', () => {
	const box = (left: number, top: number, right: number, bottom: number) => ({ left, top, right, bottom });
	it('is one for each line', () => {
		expect(joinBoxes([box(0, 0, 50, 10), box(52, 0, 90, 10), box(0, 14, 40, 24)])).toEqual([box(0, 0, 90, 10), box(0, 14, 40, 24)]);
	});
	it('keeps columns apart', () => {
		expect(joinBoxes([box(0, 0, 50, 10), box(200, 0, 250, 10)])).toHaveLength(2);
	});
	it('works on a page on its side', () => {
		expect(joinBoxes([box(0, 0, 10, 50), box(0, 52, 10, 90), box(14, 0, 24, 40)])).toEqual([box(0, 0, 10, 90), box(14, 0, 24, 40)]);
	});
});

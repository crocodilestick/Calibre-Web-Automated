import { describe, expect, it } from 'vitest';
import { NO_FILTERS, browseRule, filterChips, filterParam, readFilters, toRules, withFilters } from './filters';

const read = (qs: string) => readFilters(new URLSearchParams(qs));
const COLUMNS = [
	{ id: 3, name: 'Mood', datatype: 'text', is_multiple: true },
	{ id: 4, name: 'Owned', datatype: 'bool', is_multiple: false },
	{ id: 5, name: 'Words', datatype: 'int', is_multiple: false },
	{ id: 6, name: 'Bought', datatype: 'datetime', is_multiple: false }
];
const short = (qs: string) =>
	(toRules(read(qs), COLUMNS)?.rules ?? []).map((r) => ('operator' in r ? [r.id, r.operator, r.value] : r));

const EVERYTHING =
	'read=reading&stars=4&tag=Fantasy&tag=Sci-Fi%2C+old&notag=Horror&lang=eng&format=EPUB&author=Kurt+Vonnegut%2C+Jr.&series=Dune&publisher=Ace&tags=all&shelf=4&about=desert+planet&pages=300..&year=1950..1999&added=30&files=some&cc_3=calm&cc_3=dark&cc_5=10..20';

describe('the address', () => {
	it('keeps every filter', () => {
		const url = new URL(`http://h/cwa/search?q=dune&sort=abc&page=4&${EVERYTHING}`);
		const next = new URL(withFilters(url, readFilters(url.searchParams)), url);
		expect(readFilters(next.searchParams)).toEqual(readFilters(url.searchParams));
		expect(next.pathname).toBe('/cwa/search');
		expect(next.searchParams.get('q')).toBe('dune');
		expect(next.searchParams.get('sort')).toBe('abc');
		expect(next.searchParams.has('page')).toBe(false);
	});
	it('is clean without filters', () => {
		expect(withFilters(new URL(`http://h/?sort=abc&${EVERYTHING}`), NO_FILTERS)).toBe('/?sort=abc');
	});
	it('drops what makes no sense', () => {
		expect(read('read=maybe&stars=9&shelf=x&pages=a..b&year=20000..&added=5&files=many&tag=&cc_x=1')).toEqual(NO_FILTERS);
		expect(filterParam(NO_FILTERS, COLUMNS)).toBeUndefined();
		expect(filterParam(read('cc_99=gone'), COLUMNS)).toBeUndefined();
	});
	it('knows no unrated book with stars', () => {
		expect(read('rated=no&stars=3')).toMatchObject({ unrated: true, stars: 0 });
	});

	it('takes half stars', () => {
		expect(short('stars=3.5')).toEqual([['rating', 'greater_or_equal', 7]]);
		expect(filterChips(read('stars=3.5'), COLUMNS, [])[0].text).toBe('3.5★ and up');
		expect(read('stars=3.2')).toEqual(NO_FILTERS);
	});
});

describe('the rules', () => {
	it('say what was chosen', () => {
		expect(short('read=unread&stars=4&notag=Horror')).toEqual([
			['read_status', 'equal', 0],
			['rating', 'greater_or_equal', 8],
			['tag', 'not_in', ['Horror']]
		]);
		expect(short('rated=no')).toEqual([['rating', 'is_empty', null]]);
	});
	it('take any or all of the tags', () => {
		expect(short('tag=a&tag=b')).toEqual([['tag', 'in', ['a', 'b']]]);
		expect(short('tag=a&tag=b&tags=all')).toEqual([['tag', 'equal', 'a'], ['tag', 'equal', 'b']]);
	});
	it('include both ends of a range', () => {
		expect(short('year=1950..1999&pages=100..300')).toEqual([
			['pages', 'greater_or_equal', 100],
			['pages', 'less_or_equal', 300],
			['pubdate', 'newer_than', '1949-12-31'],
			['pubdate', 'older_than', '2000-01-01']
		]);
		expect(short('cc_6=2024-01-01..2024-02-29')).toEqual([
			['cc_6', 'newer_than', '2023-12-31'],
			['cc_6', 'older_than', '2024-03-01']
		]);
	});
	it("leave out books without a date from 'up to'", () => {
		expect(short('year=..1900')).toEqual([['pubdate', 'newer_than', '0101-01-02'], ['pubdate', 'older_than', '1901-01-01']]);
	});
	it('cover custom columns', () => {
		expect(short('cc_3=calm&cc_4=0&cc_5=..20')).toEqual([['cc_3', 'in', ['calm']], ['cc_4', 'equal', 0], ['cc_5', 'less_or_equal', 20]]);
	});
	it('name a browse page', () => {
		expect(browseRule('tags', '7', 'Fantasy')).toMatchObject({ id: 'tag', operator: 'equal', value: 'Fantasy' });
		expect(browseRule('languages', 'eng', 'English')).toMatchObject({ id: 'language', value: 'eng' });
		expect(browseRule('tags', '-1', 'None')).toBeNull();
		expect(browseRule('ratings', '3', '4★')).toBeNull();
	});
});

describe('the chips', () => {
	const chips = (qs: string) => filterChips(read(qs), COLUMNS, [{ id: 4, name: 'Beach' }]);
	it('take off one filter each', () => {
		const all = chips(EVERYTHING);
		expect(new Set(all.map((c) => c.key)).size).toBe(all.length);
		for (const chip of all) expect(filterChips(chip.without, COLUMNS, [])).toHaveLength(all.length - 1);
	});
	it('read as words', () => {
		expect(chips('stars=4&shelf=4&year=..1900&cc_4=1&notag=Horror&lang=eng').map((c) => c.text)).toEqual([
			'4★ and up', 'Horror', 'English', 'On Beach', 'Published up to 1900', 'Owned: Yes'
		]);
	});
});

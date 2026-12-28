import { describe, expect, it } from 'vitest';
import { pageFrom, safeNext, sortFrom, withParams } from './paging';

const u = (s: string) => new URL(s, 'http://host');

describe('paging', () => {
	it('pageFrom', () => {
		expect(pageFrom(u('/books'))).toBe(1);
		expect(pageFrom(u('/books?page=3'))).toBe(3);
		for (const bad of ['0', '-2', '1.5', 'abc', '']) expect(pageFrom(u(`/?page=${bad}`))).toBe(1);
	});

	it('sortFrom accepts only allowed values', () => {
		const allowed = ['new', 'old'] as const;
		expect(sortFrom(u('/?sort=old'), allowed)).toBe('old');
		expect(sortFrom(u('/?sort=evil'), allowed)).toBeUndefined();
		expect(sortFrom(u('/'), allowed)).toBeUndefined();
	});

	it('withParams replaces, adds and removes', () => {
		const url = u('/books?page=2&sort=new&q=x');
		expect(withParams(url, { page: 3 })).toBe('/books?page=3&sort=new&q=x');
		expect(withParams(url, { page: null, q: '' })).toBe('/books?sort=new');
		expect(withParams(url, { tag: 'a b' })).toBe('/books?page=2&sort=new&q=x&tag=a+b');
		expect(url.search).toBe('?page=2&sort=new&q=x');
	});

	it('safeNext keeps paths on this server only', () => {
		expect(safeNext('/book/1?x=1', '')).toBe('/book/1?x=1');
		expect(safeNext('/cwa/book/1', '/cwa')).toBe('/cwa/book/1');
		expect(safeNext('/book/1', '/cwa')).toBe('/cwa/');
		for (const bad of [null, '', 'book', 'https://evil.example/', '//evil.example', '/\\evil.example', '/\t/evil.example', '/\n/evil.example'])
			expect(safeNext(bad, '')).toBe('/');
	});
});

import { describe, expect, it } from 'vitest';
import { languageName } from '.';
import { readsAsText, transformScript, transformSvelte } from '../../../i18n/transform.mjs';

const svelte = (code: string): string => transformSvelte(code, 'src/routes/x/+page.svelte').code;
const script = (code: string): string => transformScript(code, 'src/lib/x.ts').code;

describe('texts found in the source', () => {
	it('wraps a sentence with a link as one text', () => {
		const out = svelte('<p>Read <a href="/x">the guide</a> first.</p>');
		expect(out).toContain('Read <0>the guide</0> first.');
		expect(out).toContain('href="/x"');
	});

	it('turns a hand-made plural into a real one', () => {
		const out = svelte("<script>let n = 2;</script><p>{n} {n === 1 ? 'book' : 'books'}</p>");
		expect(out).toContain('{0} book');
		expect(out).toContain('{0} books');
	});

	it('wraps attributes people see, and leaves the others', () => {
		const out = svelte('<input placeholder="Search books" class="input mt-1" autocomplete="off" />');
		expect(out).toMatch(/__t\(["'`]Search books/);
		expect(out).toContain('class="input mt-1"');
	});

	it('leaves code that shows no text alone', () => {
		expect(script("const url = '/api/v1/books'; fetch(url, { method: 'POST' });")).not.toContain('__t');
	});

	it('leaves the name of an HTTP header alone', () => {
		// "Accept" is also a button, so it has translations; a browser refuses most of them as a header.
		expect(script("xhr.setRequestHeader('Accept', 'application/json');")).not.toContain('__t');
	});

	it('tells texts from keys, classes and paths', () => {
		expect(['Save changes', 'Loading…', 'No books here yet.'].every((s) => readsAsText(s))).toBe(true);
		expect(['bg-surface text-sm', '/login', 'EPUB', 'cover_url', 'image/png'].some((s) => readsAsText(s))).toBe(false);
	});
});

describe('languageName', () => {
	it('names a language in its own words', () => {
		expect(languageName('de')).toBe('Deutsch');
		expect(languageName('pt_BR')).toContain('Brasil');
	});
	it('keeps a code it does not know', () => {
		expect(languageName('not a code')).toBe('not a code');
	});
});

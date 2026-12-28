import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';
import { HOME_PAGES, markOpened, reopen, takeOpening } from './home';

describe('home page (#381)', () => {
	it('only the first page of a visit, or the one after signing in, jumps home', () => {
		expect(takeOpening()).toBe(true);
		expect(takeOpening()).toBe(false);
		reopen();
		markOpened(); // opened on another page: no jump when Books is visited later
		expect(takeOpening()).toBe(false);
		reopen();
		expect(takeOpening()).toBe(true);
	});

	it('offers exactly the pages the server accepts', () => {
		const py = readFileSync(new URL('../../../cps/api/profile.py', import.meta.url), 'utf8');
		const block = py.slice(py.indexOf('HOME_PAGES = '), py.indexOf('def user_home_page'));
		const quoted = [...block.matchAll(/"([^"]+)"/g)].map((m) => m[1]);
		const browse = quoted.slice(quoted.indexOf('browse/') + 1, quoted.indexOf('lists/'));
		const lists = quoted.slice(quoted.indexOf('lists/') + 1);
		const server = ['books', 'shelves', ...browse.map((k) => `browse/${k}`), ...lists.map((k) => `lists/${k}`)];
		expect(HOME_PAGES.map((p) => p.value).sort()).toEqual(server.sort());
	});
});

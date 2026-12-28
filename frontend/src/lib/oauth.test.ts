import { describe, expect, it } from 'vitest';
import { needsHttps, oauthHref } from './oauth';

describe('oauthHref', () => {
	it('adds next to the provider login url', () => {
		expect(oauthHref('/login/google', '/')).toBe('/login/google?next=%2F');
	});
	it('starts on the public address when the server says so', () => {
		expect(oauthHref('https://books.example.com/login/google', '/')).toBe(
			'https://books.example.com/login/google?next=%2F'
		);
	});
	it('keeps a query the server already put on the url', () => {
		expect(oauthHref('/login/generic?x=1', '/book/3?tab=a')).toBe(
			'/login/generic?x=1&next=%2Fbook%2F3%3Ftab%3Da'
		);
	});
});

describe('needsHttps', () => {
	const at = (url: string) => new URL(url);
	it('is true only on plain http when the server wants https', () => {
		expect(needsHttps(true, at('http://192.168.0.10:8083/login'))).toBe(true);
		expect(needsHttps(true, at('https://books.example.com/login'))).toBe(false);
		expect(needsHttps(false, at('http://192.168.0.10:8083/login'))).toBe(false);
		expect(needsHttps(undefined, at('http://192.168.0.10:8083/login'))).toBe(false);
	});
	it('leaves localhost alone', () => {
		expect(needsHttps(true, at('http://localhost:5173/login'))).toBe(false);
	});
});

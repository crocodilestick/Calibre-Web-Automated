import { describe, expect, it } from 'vitest';
import { formatLocale } from './index';

describe('how dates are written', () => {
	const date = new Date(2026, 11, 24);
	it('follows the language of the app', () => {
		const written = (tag: string) => date.toLocaleDateString(tag, { weekday: 'long' });
		expect(written(formatLocale('de', ['en-US']))).toBe('Donnerstag');
		expect(written(formatLocale('en', ['de-DE', 'de']))).toBe('Thursday');
		expect(formatLocale('pt_BR', ['en-US'])).toBe('pt-BR');
	});
	it('keeps the habits of the browser and its region', () => {
		expect(formatLocale('en', ['en-GB', 'en-US'])).toBe('en-GB');
		expect(formatLocale('en', ['de'])).toBe('en-DE');
		expect(date.toLocaleDateString('en-DE')).toBe('24/12/2026');
	});
	it('survives a browser that names no usable language', () => {
		expect(formatLocale('fr', [])).toBe('fr');
		expect(formatLocale('fr', ['not a language'])).toBe('fr');
	});
});

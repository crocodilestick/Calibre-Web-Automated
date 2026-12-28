import { describe, expect, it } from 'vitest';
import { formatBytes, formatDate, formatYear, joinNames, seriesIndex, stars } from './format';

describe('format', () => {
	it('formatDate handles empty and invalid input', () => {
		expect(formatDate(null)).toBe('');
		expect(formatDate('')).toBe('');
		expect(formatDate('not a date')).toBe('not a date');
		expect(formatDate('2024-01-15T12:00:00Z')).toMatch(/2024/);
	});

	it('formatYear', () => {
		expect(formatYear('2019-06-01T00:00:00')).toBe('2019');
		expect(formatYear(undefined)).toBe('');
	});

	it('formatBytes', () => {
		expect(formatBytes(null)).toBe('');
		expect(formatBytes(0)).toBe('');
		expect(formatBytes(-3)).toBe('');
		expect(formatBytes(512)).toBe('512 B');
		expect(formatBytes(1023)).toBe('1023 B');
		expect(formatBytes(1024)).toBe('1.0 KB');
		expect(formatBytes(1536)).toBe('1.5 KB');
		expect(formatBytes(200 * 1024)).toBe('200 KB');
		expect(formatBytes(5 * 1024 ** 3)).toBe('5.0 GB');
		expect(formatBytes(3000 * 1024 ** 3)).toBe('3000 GB');
	});

	it('formatBytes never shows 1024 of a unit', () => {
		expect(formatBytes(1024 * 1024 - 1)).toBe('1.0 MB');
		expect(formatBytes(1024 * 1024 * 1024 - 100)).toBe('1.0 GB');
	});

	it('stars halves the 0-10 rating', () => {
		expect(stars(null)).toBe(0);
		expect(stars(0)).toBe(0);
		expect(stars(7)).toBe(3.5);
		expect(stars(10)).toBe(5);
	});

	it('seriesIndex', () => {
		expect(seriesIndex(null)).toBe('');
		expect(seriesIndex(undefined)).toBe('');
		expect(seriesIndex(0)).toBe('0');
		expect(seriesIndex(3)).toBe('3');
		expect(seriesIndex(2.5)).toBe('2.5');
		expect(seriesIndex(1.333333)).toBe('1.33');
	});

	it('joinNames', () => {
		expect(joinNames([])).toBe('');
		expect(joinNames(['a', 'b', 'c'])).toBe('a, b, c');
		expect(joinNames(['a', 'b', 'c', 'd', 'e'])).toBe('a, b, c +2');
		expect(joinNames(['a', 'b'], 1)).toBe('a +1');
	});
});

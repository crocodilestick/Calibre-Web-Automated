import { describe, expect, it } from 'vitest';
import { koreader } from './koreader';

describe('highlightExportUrl', () => {
	it('links one book or all of them', () => {
		expect(koreader.highlightExportUrl('md', 7)).toBe('/api/v1/books/7/highlights/export?format=md');
		expect(koreader.highlightExportUrl('csv')).toBe('/api/v1/highlights/export?format=csv');
	});
});

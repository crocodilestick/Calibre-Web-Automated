import { describe, expect, it } from 'vitest';
import { inkOf, swatchOf, toMarks } from './highlights';

describe('highlight colours', () => {
	it('match the names other apps use', () => {
		expect(swatchOf('violet')).toBe('violet');
		expect(swatchOf('purple')).toBe('violet');
		expect(swatchOf('Orange')).toBe('yellow');
		expect(swatchOf('#123456')).toBeNull();
		expect(swatchOf(null)).toBeNull();
	});
	it('draw an app’s own hex, and yellow for anything unknown', () => {
		expect(inkOf('#123456')).toBe('#123456');
		expect(inkOf('red;fill:url(x)')).toBe(inkOf('yellow'));
		expect(inkOf(undefined)).toBe(inkOf('yellow'));
	});
});

describe('toMarks', () => {
	const base = { chapter: null, page: null, time: null, note: null };
	it('leaves out a few words whose place in this file is not known', () => {
		const marks = toMarks([
			{ ...base, id: 1, text: 'Alice', cfi: null },
			{ ...base, id: 2, text: 'Alice', cfi: 'epubcfi(/6/4!/4,/1:0,/1:5)' },
			{ ...base, id: 3, text: 'Alice was beginning to get very tired', cfi: null },
			{ ...base, text: 'KOReader' }
		]);
		expect(marks.map((m) => m.id)).toEqual([2, 3, undefined]);
	});
});

describe('pieces', async () => {
	const { pieces } = await import('./touch-select');
	const cut = (text: string, lang?: string) => pieces(text, lang).map(([a, b]) => text.slice(a, b));
	it('are whole words and the marks between them, without the spaces', () => {
		expect(cut('“Oh dear!”  I don’t.')).toEqual(['“', 'Oh', 'dear', '!', '”', 'I', 'don’t', '.']);
	});
	it('finds words in a language written without spaces, and survives a bad lang', () => {
		expect(cut('吾輩は猫である', 'ja').length).toBeGreaterThan(2);
		expect(cut('two words', 'not a language')).toEqual(['two', 'words']);
	});
});

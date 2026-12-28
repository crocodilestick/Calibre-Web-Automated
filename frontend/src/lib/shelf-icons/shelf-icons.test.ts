import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';
import { RECIPES } from '$lib/components/shelves/recipes';
import { cleanGroup, validateGroup } from '$lib/components/shelves/rules';
import { lineIconValue, parseLineIcon, shelfIcon } from '$lib/shelf-icon';
import raw from './emoji.json';
import { asEmoji, parseEmojiData, searchEmoji, searchLineIcons } from './emoji';
import { LINE_ICONS, TINTS } from './line-icons';

const data = parseEmojiData(raw as never);

describe('line icon values', () => {
	it('round-trips id and tint', () => {
		expect(lineIconValue('feather')).toBe('ns:feather');
		expect(lineIconValue('feather', 'rose')).toBe('ns:feather:rose');
		expect(parseLineIcon('ns:feather:rose')).toMatchObject({ icon: { id: 'feather' }, tint: 'rose' });
		expect(parseLineIcon('ns:feather')).toMatchObject({ icon: { id: 'feather' }, tint: null });
	});

	it('rejects unknown icons and tints', () => {
		expect(parseLineIcon('ns:nope')).toBeNull();
		expect(parseLineIcon('ns:feather:neon')).toBeNull();
		expect(parseLineIcon('ns:feather:rose:x')).toBeNull();
		expect(parseLineIcon('🪄')).toBeNull();
	});

	it('shelfIcon tells emoji, line icons and legacy glyphicons apart', () => {
		expect(shelfIcon('ns:moon:sky')).toMatchObject({ kind: 'line', tint: 'sky' });
		expect(shelfIcon('🐉')).toEqual({ kind: 'emoji', text: '🐉' });
		expect(shelfIcon('glyphicon-star')).toEqual({ kind: 'icon', name: 'star' });
		expect(shelfIcon('ns:missing')).toEqual({ kind: 'icon', name: 'sparkles' });
	});

	it('every icon has unique id, a label, a fallback emoji and SVG', () => {
		expect(new Set(LINE_ICONS.map((i) => i.id)).size).toBe(LINE_ICONS.length);
		expect(LINE_ICONS.length).toBeGreaterThan(80);
		for (const i of LINE_ICONS) {
			expect(i.label).toBeTruthy();
			expect(shelfIcon(i.emoji).kind).toBe('emoji');
			expect(i.svg).toMatch(/^<(path|circle|rect|line|polyline|polygon|ellipse) /);
			expect(i.svg).not.toMatch(/<script|on\w+=/i);
			// Stored values must fit the API's 64-character icon limit with the longest tint.
			expect(lineIconValue(i.id, 'brass').length).toBeLessThanOrEqual(64);
		}
	});

	it('tints in app.css match the generated palette', () => {
		const css = readFileSync(new URL('../../app.css', import.meta.url), 'utf8');
		for (const [name, [dark, light]] of Object.entries(TINTS)) {
			expect(css).toContain(`--cwa-tint-${name}: ${dark};`);
			expect(css).toContain(`--cwa-tint-${name}: ${light};`);
		}
	});

	it('searches labels, keywords and groups', () => {
		expect(searchLineIcons(LINE_ICONS, 'fantasy').map((i) => i.id)).toContain('sword');
		expect(searchLineIcons(LINE_ICONS, 'sci-fi').map((i) => i.id)).toEqual(expect.arrayContaining(['rocket', 'orbit']));
		expect(searchLineIcons(LINE_ICONS, '')).toHaveLength(LINE_ICONS.length);
		expect(searchLineIcons(LINE_ICONS, 'zzzz')).toEqual([]);
	});
});

describe('emoji', () => {
	it('has every emoji group but skin-tone components, and well over a thousand emoji', () => {
		expect(data.emoji.length).toBeGreaterThan(1800);
		expect(data.groups.map((g) => g.label)).toEqual([
			'Smileys',
			'People',
			'Nature',
			'Food',
			'Places',
			'Activities',
			'Objects',
			'Symbols',
			'Flags'
		]);
		expect(new Set(data.emoji.map((e) => e.char)).size).toBe(data.emoji.length);
	});

	it('finds by name, keyword and shortcode, best match first', () => {
		expect(searchEmoji(data.emoji, 'dragon')[0].char).toBe('🐉');
		expect(searchEmoji(data.emoji, 'books').map((e) => e.char)).toContain('📚');
		expect(searchEmoji(data.emoji, 'tada').map((e) => e.char)).toContain('🎉');
		expect(searchEmoji(data.emoji, 'red heart')[0].char).toBe('❤️');
		expect(searchEmoji(data.emoji, 'qwxz')).toEqual([]);
	});

	it('recognises a pasted emoji but not text', () => {
		expect(asEmoji('🫠')).toBe('🫠');
		expect(asEmoji(' 🧙‍♀️ ')).toBe('🧙‍♀️');
		expect(asEmoji('🇩🇪')).toBe('🇩🇪');
		expect(asEmoji('dragon')).toBeNull();
		expect(asEmoji('🐉🐉')).toBeNull();
		expect(asEmoji('')).toBeNull();
	});
});

describe('recipes', () => {
	it('are valid rules with valid icons', () => {
		for (const r of RECIPES) {
			const rules = r.rules();
			expect(validateGroup(rules)).toBe('');
			expect(cleanGroup(rules).rules.length).toBeGreaterThan(0);
			expect(parseLineIcon(r.icon)).not.toBeNull();
		}
	});

	it('hand out fresh copies', () => {
		const a = RECIPES[0].rules();
		a.rules.pop();
		expect(RECIPES[0].rules().rules).toHaveLength(1);
	});
});

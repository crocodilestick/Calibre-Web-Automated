import { describe, expect, it } from 'vitest';
import { PAGE_WIDTH_MAX, PAGE_WIDTH_MIN, SPINE_COLOR_NAMES, SPINE_PALETTE, colorIndexFor, colorsFor, isUprightSpine, spineFor, surname, widthFromPages } from './spines';

describe('spines', () => {
	it('names every colour and knows a book\'s own', () => {
		expect(SPINE_COLOR_NAMES.length).toBe(SPINE_PALETTE.length);
		expect(SPINE_PALETTE[colorIndexFor(7, 'Dune')]).toEqual(colorsFor(7, 'Dune'));
	});

	it('is deterministic and uses the palette', () => {
		expect(spineFor(7, 'Dune')).toEqual(spineFor(7, 'Dune'));
		expect(colorsFor(7, 'Dune')).toEqual(colorsFor(7, 'Dune'));
		const look = spineFor(7, 'Dune');
		expect(SPINE_PALETTE).toContainEqual([look.bg, look.fg]);
		expect(colorsFor(7, 'Dune')).toEqual([look.bg, look.fg]);
	});

	it('keeps sizes within bounds and scales them', () => {
		for (let id = 1; id < 200; id++) {
			const { width, height } = spineFor(id, 'x'.repeat(id % 50));
			expect(width).toBeGreaterThanOrEqual(30);
			expect(width).toBeLessThanOrEqual(30 + 18 + 9);
			expect(height).toBeGreaterThanOrEqual(128);
			expect(height).toBeLessThan(240);
		}
		const full = spineFor(3, 'Title');
		const half = spineFor(3, 'Title', 0.5);
		expect(Math.abs(half.width - full.width / 2)).toBeLessThanOrEqual(1);
		expect(Math.abs(half.height - full.height / 2)).toBeLessThanOrEqual(1);
	});

	it('sizes width by page count on a log curve, clamped', () => {
		expect(widthFromPages(0)).toBe(PAGE_WIDTH_MIN);
		expect(widthFromPages(1500)).toBe(PAGE_WIDTH_MAX);
		expect(widthFromPages(9000)).toBe(PAGE_WIDTH_MAX);
		expect(widthFromPages(100)).toBe(29);
		expect(widthFromPages(300)).toBe(36);
		expect(widthFromPages(1000)).toBe(55);
		// Strictly wider as books get longer, so 300 vs 400 pages still reads.
		expect(widthFromPages(400)).toBeGreaterThan(widthFromPages(300));
		expect(widthFromPages(300, 0.5)).toBe(18);
	});

	it('uses the page count when given and the varied width otherwise', () => {
		expect(spineFor(7, 'Dune', 1, 1000).width).toBe(55);
		expect(spineFor(7, 'Dune', 1, null)).toEqual(spineFor(7, 'Dune'));
		expect(spineFor(7, 'Dune', 1, 0)).toEqual(spineFor(7, 'Dune'));
		// Height and colour never depend on pages.
		const a = spineFor(7, 'Dune', 1, 120);
		const b = spineFor(7, 'Dune');
		expect([a.height, a.bg, a.fg]).toEqual([b.height, b.bg, b.fg]);
	});

	it('spreads colours over the palette', () => {
		const used = new Set(Array.from({ length: 100 }, (_, i) => colorsFor(i)[0]));
		expect(used.size).toBeGreaterThan(5);
	});

	it('surname', () => {
		expect(surname([])).toBe('');
		expect(surname(['Ursula K. Le Guin', 'Other'])).toBe('Guin');
		expect(surname(['  Plato  '])).toBe('Plato');
		expect(surname(['   '])).toBe('');
	});

	it('marks spines with CJK scripts as upright and leaves other scripts rotated', () => {
		expect(isUprightSpine('三体', '刘慈欣')).toBe(true);
		expect(isUprightSpine('紅樓夢')).toBe(true);
		expect(isUprightSpine('𠮷野家')).toBe(true);
		expect(isUprightSpine('吾輩は猫である', '夏目漱石')).toBe(true);
		expect(isUprightSpine('こころ')).toBe(true);
		expect(isUprightSpine('ノルウェイの森')).toBe(true);
		expect(isUprightSpine('채식주의자', '한강')).toBe(true);
		expect(isUprightSpine('ㄅㄆㄇ')).toBe(true);
		expect(isUprightSpine('深入理解 Linux 内核', 'Bovet')).toBe(true);
		expect(isUprightSpine('The Three-Body Problem', '刘慈欣')).toBe(true);

		expect(isUprightSpine('Dune', 'Herbert')).toBe(false);
		expect(isUprightSpine("You Mean I'm Not Lazy, Stupid or Crazy?!", 'Kelly')).toBe(false);
		expect(isUprightSpine('Les Misérables', 'Hugo')).toBe(false);
		expect(isUprightSpine('Война и мир', 'Толстой')).toBe(false);
		expect(isUprightSpine('1984', '')).toBe(false);
		expect(isUprightSpine('', null, undefined)).toBe(false);
	});
});

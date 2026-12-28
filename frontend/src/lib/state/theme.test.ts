import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';
import { PALETTES, isPalette, paletteGround } from './theme.svelte';

const css = readFileSync(new URL('../../app.css', import.meta.url), 'utf8');
const html = readFileSync(new URL('../../app.html', import.meta.url), 'utf8');

describe('night palettes', () => {
	it('every palette but the default has an app.css block with the same ground', () => {
		for (const p of PALETTES.filter((p) => p.key !== 'night')) {
			const block = css.match(new RegExp(`\\[data-palette='${p.key}'\\] \\{([^}]*)\\}`));
			expect(block, p.key).not.toBeNull();
			expect(block![1]).toContain(`--cwa-bg: ${p.bg};`);
		}
	});

	it('the pre-paint script knows every ground', () => {
		for (const p of PALETTES.filter((p) => p.key !== 'night')) expect(html).toContain(`${p.key}: ["${p.bg}", "${p.day.bg}"]`);
	});

	it('every palette but the default has a daylight block with its paper', () => {
		for (const p of PALETTES.filter((p) => p.key !== 'night')) {
			const block = css.match(new RegExp(`\\[data-theme='light'\\]\\[data-palette='${p.key}'\\] \\{([^}]*)\\}`));
			expect(block, p.key).not.toBeNull();
			expect(block![1]).toContain(`--cwa-bg: ${p.day.bg};`);
		}
	});

	it('the default ground is Night Shelf green', () => {
		expect(css).toContain(`--cwa-bg: ${paletteGround('night')};`);
		expect(isPalette('oxblood')).toBe(true);
		expect(isPalette('toString')).toBe(false);
	});
});

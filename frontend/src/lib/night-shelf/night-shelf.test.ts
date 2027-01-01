import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';

const css = readFileSync(new URL('./night-shelf.css', import.meta.url), 'utf8');

/** The custom properties a rule sets, without the two font stacks. */
function colours(selector: string): string[] {
	const start = css.indexOf(`\n${selector} {`);
	expect(start, selector).toBeGreaterThan(-1);
	const block = css.slice(start, css.indexOf('}', start));
	return [...block.matchAll(/(--ns-[\w-]+):/g)].map((m) => m[1]).filter((name) => !['--ns-serif', '--ns-ui'].includes(name));
}

describe('the Night Shelf pages in daylight (#1859)', () => {
	it('give every night colour a daylight one', () => {
		expect(colours('.ns').length).toBeGreaterThan(0);
		expect(colours(":root[data-theme='light'] .ns")).toEqual(colours('.ns'));
	});

	it('keep the lettering on the dark book spines light', () => {
		const night = css.match(/\n\.ns \{[^}]*--ns-ink: (#\w+);/)![1];
		const spine = css.slice(css.indexOf(":root[data-theme='light'] .ns .ns-spine {"));
		expect(spine.slice(0, spine.indexOf('}'))).toContain(`--ns-ink: ${night};`);
	});
});

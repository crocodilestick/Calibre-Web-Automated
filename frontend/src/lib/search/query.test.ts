import { describe, expect, it } from 'vitest';
import { COMMANDS, matchCommands, parseQuery, rank, score, tokens } from './query';

describe('parseQuery', () => {
	it('treats plain text as a search of everything', () => {
		expect(parseQuery('  dune ')).toEqual({ mode: 'all', term: 'dune' });
	});
	it('lists filters while the command is being typed', () => {
		expect(parseQuery('/')).toEqual({ mode: 'commands', partial: '' });
		expect(parseQuery('/set')).toEqual({ mode: 'commands', partial: 'set' });
	});
	it('scopes to a filter once a space follows it', () => {
		const p = parseQuery('/settings formats');
		expect(p.mode === 'scoped' && p.command.scope === 'settings' && p.term === 'formats').toBe(true);
		const empty = parseQuery('/shelves ');
		expect(empty.mode === 'scoped' && empty.term === '').toBe(true);
	});
	it('accepts aliases and unambiguous prefixes', () => {
		const alias = parseQuery('/shelf sci');
		expect(alias.mode === 'scoped' && alias.command.scope === 'shelves').toBe(true);
		const prefix = parseQuery('/pub tor');
		expect(prefix.mode === 'scoped' && prefix.command.scope === 'publishers').toBe(true);
	});
	it("keeps offering filters for one that doesn't exist", () => {
		expect(parseQuery('/nope term')).toEqual({ mode: 'commands', partial: 'nope' });
	});
	it('only knows the filters it is given', () => {
		const noAuthors = COMMANDS.filter((c) => c.scope !== 'authors');
		expect(parseQuery('/authors x', noAuthors).mode).toBe('commands');
	});
});

describe('matchCommands', () => {
	it('puts exact names and aliases first', () => {
		expect(matchCommands('s').map((c) => c.name)).toEqual(['series', 'shelves', 'settings']);
		expect(matchCommands('set')[0].name).toBe('settings');
		expect(matchCommands('').length).toBe(COMMANDS.length);
	});
});

describe('ranking', () => {
	it('drops plural endings and accents', () => {
		expect(tokens('Formats Élan class')).toEqual(['format', 'elan', 'class']);
	});
	it('ignores stop words', () => {
		expect(tokens('the art of war')).toEqual(['art', 'war']);
		expect(score('the', [{ text: 'Keep the original', weight: 10 }])).toBe(0);
	});
	it('needs every word somewhere', () => {
		expect(score('target format', [{ text: 'Target format', weight: 10 }])).toBeGreaterThan(0);
		expect(score('target pdf', [{ text: 'Target format', weight: 10 }])).toBe(0);
	});
	it('ranks label hits over description hits', () => {
		const items = [
			{ label: 'Never convert', description: 'Books in these formats are imported as they are.' },
			{ label: 'Format priority', description: 'Used to pick the copy to keep.' },
			{ label: 'Ignored formats', description: 'Left out during ingest.' },
			{ label: 'Port', description: 'Server port.' }
		];
		const ranked = rank(items, 'formats', (i) => [
			{ text: i.label, weight: 10 },
			{ text: i.description, weight: 1.5 }
		]).map((i) => i.label);
		expect(ranked).toEqual(['Format priority', 'Ignored formats', 'Never convert']);
	});
});

describe('the /get filter', () => {
	it('scopes to download sources by name or alias', () => {
		for (const text of ['/get dune', '/download dune', '/fetch dune']) {
			const p = parseQuery(text);
			expect(p.mode === 'scoped' && p.command.scope === 'get' && p.term === 'dune').toBe(true);
		}
	});
	it('is left out when not available', () => {
		const without = COMMANDS.filter((c) => c.scope !== 'get');
		expect(parseQuery('/get dune', without).mode).toBe('commands');
	});
});

import { describe, expect, it } from 'vitest';
import { anyOf, nameList, withDraft, withoutOutcome } from './fields';

describe('nameList and anyOf', () => {
	it('name a few and count the rest', () => {
		expect(nameList(['SF'])).toBe('“SF”');
		expect(nameList(['SF', 'Sci-Fi'])).toBe('“SF” and “Sci-Fi”');
		expect(nameList(['a', 'b', 'c', 'd', 'e'], 3)).toBe('“a”, “b”, “c” and 2 more');
		expect(anyOf(['a', 'b', 'c', 'd', 'e'])).toBe('“a”, “b”, “c” or 2 others');
	});
	it('never say "1 more" where the name fits', () => {
		expect(nameList(['a', 'b', 'c', 'd'], 3)).toBe('“a”, “b”, “c” and “d”');
		expect(anyOf(['a', 'b', 'c', 'd'])).toBe('“a”, “b”, “c” or “d”');
	});
});

describe('withoutOutcome', () => {
	it('drops what the other names become', () => {
		expect(withoutOutcome(['USA', 'american'], ['American'])).toEqual(['USA']);
	});
	it('leaves a split and a name that is kept', () => {
		expect(withoutOutcome(['USA', 'American'], ['American', 'Novel'])).toEqual(['USA', 'American']);
		expect(withoutOutcome(['American'], ['American'])).toEqual(['American']);
	});
});

describe('withDraft', () => {
	it('counts what is still typed, each name once', () => {
		expect(withDraft('tags', ['SF'], 'sf, Space ,')).toEqual(['SF', 'Space']);
		expect(withDraft('publishers', [], 'Tor, Forge')).toEqual(['Tor, Forge']);
	});
	it('lets a typed name take the place of the only one', () => {
		expect(withDraft('series', ['Dune'], 'Dune Saga', false)).toEqual(['Dune Saga']);
	});
	it('waits for a language to be picked', () => {
		expect(withDraft('languages', ['deu'], 'Ger')).toEqual(['deu']);
	});
});

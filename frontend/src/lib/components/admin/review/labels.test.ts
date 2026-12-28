import { describe, expect, it } from 'vitest';
import type { ReviewItem } from '$api';
import { matchNotes, matchText, valueText } from './labels';

const match = (m: Partial<NonNullable<ReviewItem['match']>>) =>
	matchText({ state: 'applied', providers: ['Google'], reason: 'title_author', closest: null, ...m });

describe('review labels', () => {
	it('shows each kind of value on one line', () => {
		expect(valueText('authors', ['Ann Author', 'Bea Second'])).toBe('Ann Author, Bea Second');
		expect(valueText('series', { name: 'Dune', index: 1.5 })).toBe('Dune #1.5');
		expect(valueText('series', { name: 'Dune', index: 1 })).toBe('Dune #1');
		expect(valueText('identifiers', { isbn: '978' })).toBe('isbn: 978');
		expect(valueText('rating', 7)).toBe('3.5 of 5 stars');
		expect(valueText('series', null)).toBe('');
		expect(valueText('tags', [])).toBe('');
	});

	it('says how sure the match was', () => {
		expect(match({ reason: 'isbn' })).toBe('Filled in by Google, matched by ISBN.');
		expect(match({ providers: ['iBDb', 'Google'] })).toBe('Filled in by iBDb and Google, matched by title and author.');
		expect(match({ reason: 'title' })).toContain('no author to confirm it');
		expect(match({ reason: 'chosen' })).toBe('Using the Google result an admin picked.');
		expect(match({ state: 'nothing_new' })).toBe('Found by Google, matched by title and author. It had nothing to add.');
	});

	it('says why the closest result was not used', () => {
		const closest = { title: 'Emma', authors: ['A. N. Other'], url: null, provider: 'Google', reason: 'author' as const };
		expect(match({ state: 'no_match', providers: [], reason: null, closest })).toBe(
			'Nothing was changed. The closest result was “Emma” by A. N. Other (Google), but the author is different.'
		);
		expect(match({ state: 'unsure', closest: { ...closest, authors: [], reason: 'title' } })).toContain('no author to confirm it');
		expect(match({ state: 'no_match', closest: null })).toContain('No metadata source knew this book');
	});

	it('says nothing without a fetch, and that one is under way', () => {
		expect(matchText(null, true)).toContain('Still looking');
		expect(matchText(null)).toBe('');
	});

	it('puts the Hardcover lookup’s scores into words', () => {
		expect(matchNotes('Different author: Possible match: title exact match (1.00), some authors match (0.20)')).toEqual({
			warning: 'Different author', notes: 'Same title'
		});
		expect(matchNotes('Good match: title partial match (0.21), all authors match (1.00), series match (1.00), series position 1.0 matches, year match (1.00)')).toEqual({
			warning: '', notes: 'Same author, same series, same series number, around the same year'
		});
		expect(matchNotes('Same ISBN, but: different title')).toEqual({ warning: 'Different title', notes: 'Same ISBN' });
		expect(matchNotes('Also titled Der Prozess: Good match: title exact match (1.00)')).toEqual({
			warning: '', notes: 'Also titled Der Prozess, same title'
		});
		expect(matchNotes('Low confidence: title partial match (0.30)')).toEqual({ warning: '', notes: '' });
		expect(matchNotes(null)).toEqual({ warning: '', notes: '' });
	});
});

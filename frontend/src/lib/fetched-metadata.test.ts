import { describe, expect, it } from 'vitest';
import { changeText, nameList } from './fetched-metadata';

describe('nameList', () => {
	it('joins names the way a sentence does', () => {
		expect([[], ['A'], ['A', 'B'], ['A', 'B', 'C']].map(nameList)).toEqual(['', 'A', 'A and B', 'A, B and C']);
	});
});

describe('changeText', () => {
	it('names only the tags and identifiers that were added', () => {
		expect(changeText({ field: 'tags', old: ['Mine'], new: ['Mine', 'Fiction', 'History'] }).now).toBe('Fiction, History');
		expect(changeText({ field: 'identifiers', old: { isbn: '1' }, new: { isbn: '1', ibdb: 'x' } }).now).toBe('ibdb: x');
	});
	it('shows what was there before only when something was', () => {
		expect(changeText({ field: 'publisher', old: '', new: 'Harper' })).toEqual({ now: 'Harper', before: '' });
		expect(changeText({ field: 'publisher', old: 'Old House', new: 'Harper' }).before).toBe('Old House');
		expect(changeText({ field: 'cover', old: true, new: true }).now).toBe('New cover');
	});
	it('says what a repair took away', () => {
		expect(changeText({ field: 'publisher', old: 'Old House', new: '' })).toEqual({ now: 'Emptied', before: 'Old House' });
		expect(changeText({ field: 'identifiers', old: { isbn: '1', kobo: 'x' }, new: { isbn: '1' } }).now).toBe('Removed kobo');
	});
	it('writes ratings and series out', () => {
		expect(changeText({ field: 'rating', old: null, new: 9 }).now).toBe('4.5 of 5 stars');
		expect(changeText({ field: 'series', old: null, new: { name: 'Dune', index: '2.0' } }).now).toBe('Dune · Book 2');
	});
});

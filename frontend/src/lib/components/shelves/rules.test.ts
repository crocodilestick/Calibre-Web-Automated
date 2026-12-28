import { describe, expect, it } from 'vitest';
import type { MagicShelfRule, MagicShelfRuleGroup } from '$api';
import {
	FIELDS,
	FIELD_BY_ID,
	OPERATOR_LABELS,
	cleanGroup,
	customFieldDefs,
	isGroup,
	needsValue,
	newGroup,
	newRule,
	normalizeGroup,
	validateGroup,
	valueFor
} from './rules';

const rule = (id: string, operator: string, value: string | number | null): MagicShelfRule => ({
	...newRule(id),
	operator,
	value
});
const group = (...rules: (MagicShelfRule | MagicShelfRuleGroup)[]): MagicShelfRuleGroup => ({
	condition: 'AND',
	rules
});

describe('field table', () => {
	it('has unique ids, labelled operators and choices where needed', () => {
		expect(FIELD_BY_ID.size).toBe(FIELDS.length);
		for (const f of FIELDS) {
			expect(f.operators.length).toBeGreaterThan(0);
			for (const op of f.operators) expect(OPERATOR_LABELS[op]).toBeTruthy();
			// The shelf field's choices are filled at run time from the user's shelves.
			if (f.kind === 'choice' && f.id !== 'shelf') expect(f.choices?.length).toBeGreaterThan(0);
		}
	});
});

describe('newRule / newGroup', () => {
	it('builds a text rule', () => {
		expect(newRule()).toEqual({
			id: 'title',
			field: 'title',
			type: 'string',
			input: 'text',
			operator: 'contains',
			value: ''
		});
	});

	it('builds a choice rule with the first choice', () => {
		expect(newRule('rating')).toMatchObject({ type: 'integer', input: 'select', operator: 'equal', value: 1 });
		expect(newRule('read_status').value).toBe(0);
	});

	it('newGroup is a valid-shaped AND group', () => {
		const g = newGroup();
		expect(g.condition).toBe('AND');
		expect(g.rules).toHaveLength(1);
		expect(isGroup(g)).toBe(true);
		expect(isGroup(g.rules[0])).toBe(false);
	});
});

describe('customFieldDefs', () => {
	it('suggests text columns and lists the values of fixed-choice ones', () => {
		const [text, choice, empty, notes] = customFieldDefs([
			{ id: 1, name: 'Genre', datatype: 'text', is_multiple: true },
			{ id: 2, name: 'Mood', datatype: 'enumeration', is_multiple: false, enum_values: ['Dark', 'Light'] },
			{ id: 3, name: 'Tone', datatype: 'enumeration', is_multiple: false, enum_values: [] },
			{ id: 4, name: 'Notes', datatype: 'comments', is_multiple: false }
		]);
		expect(text.values).toBe('search');
		expect(choice.values).toEqual(['Dark', 'Light']);
		expect(empty.values).toBeUndefined();
		expect(notes.values).toBeUndefined();
	});
});

describe('needsValue', () => {
	it('is false only for empty checks', () => {
		expect(needsValue('is_empty')).toBe(false);
		expect(needsValue('is_not_null')).toBe(false);
		expect(needsValue('contains')).toBe(true);
	});
});

describe('validateGroup', () => {
	it('accepts complete rules', () => {
		expect(
			validateGroup(
				group(
					rule('title', 'contains', 'dune'),
					rule('tag', 'is_empty', ''),
					rule('pubdate', 'newer_than', '30'),
					rule('timestamp', 'older_than', '2024-01-15'),
					rule('series_index', 'greater', '2.5'),
					{ condition: 'OR', rules: [rule('rating', 'equal', 8)] }
				)
			)
		).toBe('');
	});

	it('rejects empty groups, including nested ones', () => {
		expect(validateGroup(group())).toBe('Every group needs at least one rule.');
		expect(validateGroup(group(rule('title', 'contains', 'x'), { condition: 'OR', rules: [] }))).toBe(
			'Every group needs at least one rule.'
		);
	});

	it('rejects missing and malformed values', () => {
		expect(validateGroup(group(rule('author', 'equal', '  ')))).toBe('Author: enter a value.');
		expect(validateGroup(group(rule('author', 'equal', null)))).toBe('Author: enter a value.');
		expect(validateGroup(group(rule('pubdate', 'newer_than', 'last week')))).toBe(
			'Published: use a number of days or YYYY-MM-DD.'
		);
		expect(validateGroup(group(rule('pubdate', 'equal', '2024-1-5')))).toMatch(/YYYY-MM-DD/);
		expect(validateGroup(group(rule('series_index', 'equal', 'two')))).toBe('Series number: enter a number.');
	});

	it('rejects unknown fields', () => {
		expect(validateGroup(group({ ...newRule(), id: 'isbn' }))).toBe('Unknown field "isbn".');
	});
});

describe('cleanGroup', () => {
	it('converts values for sending', () => {
		const cleaned = cleanGroup(
			group(
				rule('title', 'contains', '  dune  '),
				rule('series_index', 'equal', '2.5'),
				rule('rating', 'greater', '6'),
				rule('tag', 'is_not_empty', 'leftover'),
				{ condition: 'OR', rules: [rule('has_cover', 'equal', '0')] }
			)
		);
		expect(cleaned.rules.map((r) => (isGroup(r) ? r.rules.map((x) => (x as MagicShelfRule).value) : r.value))).toEqual([
			'dune',
			2.5,
			6,
			null,
			[0]
		]);
		expect((cleaned.rules[2] as MagicShelfRule).type).toBe('integer');
		expect(cleaned.rules[4]).toMatchObject({ condition: 'OR' });
	});

	it('does not mutate its input', () => {
		const g = group(rule('title', 'contains', ' x '));
		cleanGroup(g);
		expect((g.rules[0] as MagicShelfRule).value).toBe(' x ');
	});
});

describe('several values in one rule', () => {
	const many = (value: string[]): MagicShelfRule => ({ ...newRule('tag'), operator: 'in', value });

	it('needs at least one value', () => {
		expect(validateGroup(group(many([])))).toBe('Tag: pick at least one value.');
		expect(validateGroup(group(many(['Fantasy'])))).toBe('');
	});

	it('keeps lists when sending and reading back', () => {
		const g = cleanGroup(group(many([' Fantasy ', '', 'Horror'])));
		expect((g.rules[0] as MagicShelfRule).value).toEqual(['Fantasy', 'Horror']);
		expect(normalizeGroup(g)).toEqual(g);
	});

	it('reads a classic single value as a list, without repeats', () => {
		const read = (value: unknown) =>
			(normalizeGroup({ rules: [{ id: 'tag', operator: 'not_in', value }] })?.rules[0] as MagicShelfRule).value;
		expect(read('Fantasy')).toEqual(['Fantasy']);
		expect(read(['Fantasy', 'Fantasy', 'Horror'])).toEqual(['Fantasy', 'Horror']);
	});

	it('carries a whole value between "is" and "is any of", but not part of one', () => {
		expect(valueFor(rule('tag', 'equal', 'Fantasy'), 'in')).toEqual(['Fantasy']);
		expect(valueFor(rule('tag', 'contains', 'lgbt'), 'in')).toEqual([]);
		expect(valueFor(many(['Fantasy', 'Horror']), 'not_in')).toEqual(['Fantasy', 'Horror']);
		expect(valueFor(many(['Fantasy', 'Horror']), 'equal')).toBe('Fantasy');
		expect(valueFor(many([]), 'contains')).toBe('');
		expect(valueFor(many(['Fantasy']), 'is_empty')).toBeNull();
	});
});

describe('normalizeGroup', () => {
	it('round trips cleaned groups', () => {
		const g = cleanGroup(
			group(
				rule('title', 'begins_with', 'The'),
				rule('read_status', 'equal', 2),
				rule('comments', 'is_empty', ''),
				{ condition: 'OR', rules: [rule('pubdate', 'newer_than', '30'), rule('series_index', 'less', '3')] }
			)
		);
		expect(normalizeGroup(g)).toEqual(g);
		expect(normalizeGroup(JSON.parse(JSON.stringify(g)))).toEqual(g);
	});

	it('reads classic QueryBuilder output', () => {
		const classic = {
			condition: 'or',
			rules: [
				{ field: 'author', operator: 'equal', value: 'Le Guin', input: 'text', type: 'string' },
				{ id: 'rating', field: 'rating', operator: 'greater', value: '6' },
				{ id: 'tag', operator: 'is_empty' }
			],
			valid: true
		};
		expect(normalizeGroup(classic)).toEqual({
			condition: 'OR',
			rules: [
				{ id: 'author', field: 'author', type: 'string', input: 'text', operator: 'equal', value: 'Le Guin' },
				{ id: 'rating', field: 'rating', type: 'integer', input: 'select', operator: 'greater', value: 6 },
				{ id: 'tag', field: 'tag', type: 'string', input: 'text', operator: 'is_empty', value: null }
			]
		});
	});

	it('defaults a missing condition to AND and a missing text value to ""', () => {
		expect(normalizeGroup({ rules: [{ id: 'title', operator: 'contains' }] })).toEqual({
			condition: 'AND',
			rules: [{ id: 'title', field: 'title', type: 'string', input: 'text', operator: 'contains', value: '' }]
		});
	});

	it('returns null for anything it cannot edit', () => {
		const bad: unknown[] = [
			null,
			'rules',
			{},
			{ rules: [] },
			{ condition: 'XOR', rules: [{ id: 'title', operator: 'equal', value: 'x' }] },
			{ rules: [null] },
			{ rules: [{ id: 'isbn', operator: 'equal', value: 'x' }] },
			{ rules: [{ id: 'title', value: 'x' }] },
			{ rules: [{ id: 'title', operator: 'in', value: ['a', 'b'] }] },
			{ rules: [{ id: 'rating', operator: 'equal', value: 11 }] },
			{ rules: [{ id: 'has_cover', operator: 'equal' }] },
			{ rules: [{ id: 'title', operator: 'equal', value: 'x' }, { condition: 'AND', rules: [] }] }
		];
		for (const raw of bad) expect(normalizeGroup(raw), JSON.stringify(raw)).toBeNull();
	});
});

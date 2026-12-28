import { describe, expect, it } from 'vitest';
import type { EditableColumn } from '$api';
import { fromInput, toInput, wasColumn } from './custom-columns';

const col = (datatype: string, value: EditableColumn['value'], is_multiple = false): EditableColumn => ({
	id: 1, key: 'custom_column_1', label: 'X', datatype, is_multiple, value
});

describe('custom columns', () => {
	it.each([
		['text', 'Noir'], ['int', 0], ['int', 412], ['float', 2.5], ['bool', true], ['bool', false],
		['rating', 7], ['datetime', '2020-05-01'], ['comments', '<p>Hi</p>'], ['enumeration', 'Calm'], ['text', null]
	])('%s %s survives the form unchanged', (type, value) => {
		const c = col(type, value);
		expect(fromInput(c, toInput(c))).toEqual(value);
	});
	it('keeps several values as a list', () => {
		const c = col('text', ['a', 'b'], true);
		expect(fromInput(c, toInput(c))).toEqual(['a', 'b']);
	});
	it('sends what is no number as typed, never as empty', () => {
		expect(fromInput(col('int', 1), 'many')).toBe('many');
	});
	it('says what it was', () => {
		expect(wasColumn(col('bool', false))).toBe('No');
		expect(wasColumn(col('comments', '<p>Tom &amp; I</p>'))).toBe('Tom & I');
		expect(wasColumn(col('int', null))).toBe('empty');
	});
});

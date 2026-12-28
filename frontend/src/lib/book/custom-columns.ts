// Custom columns on the book edit page: what the form holds for each, and what is sent.
import type { EditableColumn } from '$api';
import { htmlText } from '../html-text';

/** Chips for a column with several values, text for every other. */
export type ColumnInput = string | string[];

export function toInput(c: EditableColumn): ColumnInput {
	const v = c.value;
	if (c.is_multiple) return Array.isArray(v) ? [...v] : [];
	if (v === null || v === undefined) return '';
	if (c.datatype === 'rating') return v ? String(Number(v) / 2) : '';
	if (c.datatype === 'datetime') return String(v).slice(0, 10);
	return String(v);
}

export function fromInput(c: EditableColumn, input: ColumnInput): unknown {
	if (Array.isArray(input)) return input;
	const text = input.trim();
	if (!text) return null;
	switch (c.datatype) {
		case 'bool':
			return text === 'true';
		case 'rating':
			return Number(text) * 2;
		case 'int':
		case 'float': {
			// Not a number: sent as typed, and the server says what is wrong.
			const n = Number(text);
			return Number.isFinite(n) ? n : text;
		}
		default:
			return input;
	}
}

export const inputs = (columns: EditableColumn[] | undefined): Record<string, ColumnInput> =>
	Object.fromEntries((columns ?? []).map((c) => [String(c.id), toInput(c)]));

export function wasColumn(c: EditableColumn): string {
	const v = toInput(c);
	if (Array.isArray(v)) return v.join(', ') || 'none';
	if (c.datatype === 'bool' && v) return v === 'true' ? 'Yes' : 'No';
	const text = c.datatype === 'comments' ? htmlText(v) : v;
	return (text.length > 80 ? text.slice(0, 79).trimEnd() + '…' : text) || 'empty';
}

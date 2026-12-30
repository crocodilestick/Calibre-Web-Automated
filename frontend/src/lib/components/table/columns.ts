// How each books-table column displays and edits (field names from cps/api/table.py).
import type { TableColumn, TableRow, TableSort, TableValue } from '$api';
import { htmlText } from '$lib/html-text';
import { NUMERIC_COLUMNS } from '$lib/sorts';

export type CellKind = 'text' | 'list' | 'number' | 'int' | 'date' | 'rating' | 'longtext' | 'bool' | 'enum';

export interface ColumnSpec {
	key: string;
	label: string;
	kind: CellKind;
	/** Sort key the server accepts, when sortable. */
	sort?: TableSort;
	/** Minimum width in rem for the wide table. */
	width: number;
	enumValues?: string[];
	required?: boolean;
	/** The field whose values the editors suggest (GET /magic-shelves/values). */
	suggest?: string;
	/** Shown but not editable in the table. */
	readonly?: boolean;
}

const BASE: Record<string, Omit<ColumnSpec, 'key'>> = {
	title: { label: 'Title', kind: 'text', sort: 'title', width: 16, required: true },
	sort: { label: 'Title sort', kind: 'text', sort: 'sort', width: 12 },
	author_sort: { label: 'Author sort', kind: 'text', sort: 'author_sort', width: 12 },
	authors: { label: 'Authors', kind: 'list', sort: 'authors', suggest: 'author', width: 14, required: true },
	series: { label: 'Series', kind: 'text', sort: 'series', suggest: 'series', width: 11 },
	series_index: { label: 'No.', kind: 'number', sort: 'series_index', width: 5 },
	tags: { label: 'Tags', kind: 'list', sort: 'tags', suggest: 'tag', width: 15 },
	publishers: { label: 'Publisher', kind: 'text', sort: 'publishers', suggest: 'publisher', width: 11 },
	languages: { label: 'Languages', kind: 'list', sort: 'languages', suggest: 'language', width: 8 },
	comments: { label: 'Comments', kind: 'longtext', width: 18 },
	pubdate: { label: 'Published', kind: 'date', sort: 'pubdate', width: 8 },
	rating: { label: 'Rating', kind: 'rating', sort: 'rating', width: 7 },
	timestamp: { label: 'Added', kind: 'date', sort: 'timestamp', width: 8, readonly: true }
};

function customKind(c: TableColumn): CellKind {
	if (c.is_multiple) return 'list';
	switch (c.datatype) {
		case 'bool':
			return 'bool';
		case 'int':
			return 'int';
		case 'float':
			return 'number';
		case 'rating':
			return 'rating';
		case 'datetime':
			return 'date';
		case 'comments':
			return 'longtext';
		case 'enumeration':
			return 'enum';
		default:
			return 'text';
	}
}

export function specFor(c: TableColumn): ColumnSpec {
	if (!c.custom) return { key: c.key, ...(BASE[c.key] ?? { label: c.key, kind: 'text', width: 10 }) };
	return {
		key: c.key,
		label: c.label ?? c.key,
		kind: customKind(c),
		sort: NUMERIC_COLUMNS.has(c.datatype ?? '') ? (c.key as TableSort) : undefined,
		width: 10,
		enumValues: c.enum_values,
		suggest: c.datatype === 'text' ? `cc_${c.id}` : undefined
	};
}

export function cellValue(row: TableRow, key: string): TableValue {
	return (row as unknown as Record<string, TableValue>)[key] ?? null;
}

export function stars(rating: number | null | undefined) {
	if (!rating) return '';
	const full = Math.floor(rating / 2);
	return '★'.repeat(full) + (rating % 2 ? '½' : '');
}

/** Plain text of a cell for display and for the mobile cards. */
export function display(row: TableRow, spec: ColumnSpec): string {
	if (spec.key === 'comments') return row.comments_excerpt;
	const v = cellValue(row, spec.key);
	if (v === null || v === undefined || v === '') return '';
	if (Array.isArray(v)) return v.join(spec.key === 'authors' ? ' & ' : ', ');
	if (spec.kind === 'rating') return stars(Number(v));
	if (spec.kind === 'bool') return v ? 'Yes' : 'No';
	if (spec.kind === 'date') return String(v).slice(0, 10);
	if (spec.kind === 'longtext') return htmlText(String(v));
	return String(v);
}

// The classic books table (cps/api/table.py): editable rows, cell and bulk edits, column settings.
import { api, type RequestOptions } from './client';

type Opts = Pick<RequestOptions, 'fetch' | 'signal'>;

export const TABLE_BULK_MAX = 500;

export type TableSort =
	| 'timestamp'
	| 'title'
	| 'sort'
	| 'author_sort'
	| 'authors'
	| 'series'
	| 'series_index'
	| 'tags'
	| 'publishers'
	| 'languages'
	| 'pubdate'
	| 'rating'
	| 'last_modified'
	| `custom_column_${number}`
	| 'id';

export interface TableColumn {
	/** Base field name, or `custom_column_<id>`. */
	key: string;
	custom: boolean;
	id?: number;
	label?: string;
	datatype?: string;
	is_multiple?: boolean;
	enum_values?: string[];
}

export type TableValue = string | number | boolean | string[] | null;

export interface TableRow {
	id: number;
	title: string;
	sort: string;
	author_sort: string;
	authors: string[];
	series: string;
	series_index: number;
	tags: string[];
	publishers: string;
	languages: string[];
	comments: string;
	comments_excerpt: string;
	pubdate: string | null;
	/** 0-10 (half stars), or null. */
	rating: number | null;
	/** Date added to the library (read-only). */
	timestamp: string | null;
	cover_url: string | null;
	[customColumn: `custom_column_${number}`]: TableValue;
}

export interface TablePage {
	items: TableRow[];
	page: number;
	per_page: number;
	total: number;
	total_unfiltered: number;
	pages: number;
	sort: TableSort;
	order: 'asc' | 'desc';
	columns: TableColumn[];
	visible: Record<string, boolean>;
}

export interface TableSettings {
	columns: TableColumn[];
	visible: Record<string, boolean>;
}

export interface TableBulkResult {
	ok: number[];
	failed: { id: number; code: string; message: string }[];
	rows: TableRow[];
}

export interface TableQuery {
	page?: number;
	per_page?: number;
	sort?: TableSort;
	order?: 'asc' | 'desc';
	q?: string;
}

export const table = {
	list: (query: TableQuery = {}, opts: Opts = {}) => api.get<TablePage>('/table', { ...query }, opts),
	/** One or more cells of one book; answers with the fresh row. */
	editCell: (bookId: number, changes: Record<string, TableValue>) =>
		api.patch<TableRow>(`/table/${bookId}`, changes),
	/** `append`: list fields whose values are added to each book's instead of replacing them. */
	bulkEdit: (bookIds: number[], changes: Record<string, TableValue>, append: string[] = []) =>
		api.post<TableBulkResult>('/table/bulk', { book_ids: bookIds, changes, append }),
	swapTitleAuthor: (bookId: number) => api.post<TableRow>(`/table/${bookId}/swap-title-author`),
	settings: (opts: Opts = {}) => api.get<TableSettings>('/table/settings', undefined, opts),
	saveSettings: (visible: Record<string, boolean>) => api.put<TableSettings>('/table/settings', { visible })
};

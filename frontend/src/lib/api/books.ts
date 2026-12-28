import { api, type RequestOptions } from './client';
import type { BookDetail, BookListItem, BookSort, BrowseKind, RuleValues, SortedPaged } from './types';

type Opts = Pick<RequestOptions, 'fetch' | 'signal'>;

export interface ListParams {
	page?: number;
	per_page?: number;
	/** "stored" uses the classic UI's saved choice. */
	sort?: BookSort | 'stored';
	/** Magic shelf rules as JSON ($lib/filters). */
	filter?: string;
}

/** The book list whose values are counted: a search, a browse page or every book. */
export interface ListContext {
	search?: string;
	kind?: BrowseKind;
	id?: string;
}

export const books = {
	list: (params: ListParams = {}, opts?: Opts) =>
		api.get<SortedPaged<BookListItem>>('/books', { ...params }, opts),
	get: (id: number, opts?: Opts) => api.get<BookDetail>(`/books/${id}`, undefined, opts),
	/** What a field holds in a list, with the number of books each value has there. */
	values: (field: string, q: string, context: ListContext & { filter?: string } = {}, opts?: Opts) =>
		api.get<RuleValues>('/books/values', { field, q, ...context }, opts)
};

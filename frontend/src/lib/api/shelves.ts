import { api, type RequestOptions } from './client';
import type {
	MagicShelf,
	MagicShelfInput,
	MagicShelfPreview,
	MagicShelfRuleGroup,
	MagicShelfWithBooks,
	RuleValues,
	Shelf,
	ShelfAddResult,
	ShelfDownloads,
	ShelfInput,
	ShelfWithBooks
} from './types';

type Opts = Pick<RequestOptions, 'fetch' | 'signal' | 'wholeLibrary'>;
type Paging = { page?: number; per_page?: number; sort?: string };

export const shelves = {
	list: (opts?: Opts) => api.get<{ items: Shelf[] }>('/shelves', undefined, opts),
	get: (id: number, params: Paging = {}, opts?: Opts) =>
		api.get<ShelfWithBooks>(`/shelves/${id}`, { ...params }, opts),
	create: (body: ShelfInput & { name: string }) => api.post<Shelf>('/shelves', body),
	update: (id: number, body: ShelfInput) => api.patch<Shelf>(`/shelves/${id}`, body),
	remove: (id: number) => api.delete<void>(`/shelves/${id}`),
	addBooks: (id: number, bookIds: number[]) =>
		api.post<ShelfAddResult>(`/shelves/${id}/books`, { book_ids: bookIds }),
	removeBook: (id: number, bookId: number) => api.delete<void>(`/shelves/${id}/books/${bookId}`),
	/** Positions 0.. in the order given; books left out keep their order after these. */
	order: (id: number, bookIds: number[]) =>
		api.put<{ id: number; book_ids: number[] }>(`/shelves/${id}/order`, { book_ids: bookIds }),
	/** Every book with its format files (needs the download role). */
	downloads: (id: number, opts?: Opts) => api.get<ShelfDownloads>(`/shelves/${id}/downloads`, undefined, opts),
	magic: {
		list: (opts?: Opts) => api.get<{ items: MagicShelf[] }>('/magic-shelves', undefined, opts),
		books: (id: number, params: Paging & { refresh?: boolean } = {}, opts?: Opts) =>
			api.get<MagicShelfWithBooks>(
				`/magic-shelves/${id}/books`,
				{ ...params, refresh: params.refresh ? '1' : undefined },
				opts
			),
		create: (body: MagicShelfInput & { name: string; rules: NonNullable<MagicShelfInput['rules']> }) =>
			api.post<MagicShelf>('/magic-shelves', body),
		preview: (rules: MagicShelfRuleGroup, shelfId?: number, opts?: Opts) =>
			api.post<MagicShelfPreview>('/magic-shelves/preview', { rules, shelf_id: shelfId ?? null }, opts),
		/** The library's values for a field, narrowed by q. `all` adds the languages no book has yet. */
		values: (field: string, q = '', { all, ...opts }: Opts & { all?: boolean } = {}) =>
			api.get<RuleValues>('/magic-shelves/values', { field, q: q || undefined, all: all ? '1' : undefined }, opts),
		update: (id: number, body: MagicShelfInput) => api.patch<MagicShelf>(`/magic-shelves/${id}`, body),
		remove: (id: number) => api.delete<void>(`/magic-shelves/${id}`),
		hide: (id: number) => api.post<{ id: number; is_hidden: boolean }>(`/magic-shelves/${id}/hide`),
		unhide: (id: number) => api.post<{ id: number; is_hidden: boolean }>(`/magic-shelves/${id}/unhide`)
	}
};

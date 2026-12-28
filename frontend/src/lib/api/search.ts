import { api, type RequestOptions } from './client';
import type { BookListItem, BookSort, QuickKind, QuickSearch, SortedPaged, SuggestKind, Suggestions } from './types';

type Opts = Pick<RequestOptions, 'fetch' | 'signal' | 'wholeLibrary'>;
type Paging = { page?: number; per_page?: number; sort?: BookSort | 'stored'; filter?: string };

export const search = {
	simple: (q: string, params: Paging = {}, opts?: Opts) =>
		api.get<SortedPaged<BookListItem>>('/search', { q, ...params }, opts),
	suggest: (kind: SuggestKind, q: string, opts?: Opts) =>
		api.get<Suggestions>('/search/suggest', { kind, q }, opts),
	/** Live results for the search bar: the first few matches of each kind, with totals. */
	quick: (q: string, kinds: readonly QuickKind[], limit = 5, opts?: Opts) =>
		api.get<QuickSearch>('/search/quick', { q, kinds: kinds.join(','), limit }, opts)
};

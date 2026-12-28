import { api, type RequestOptions } from './client';
import type { AuthorInfo, BookSort, BrowseBooks, BrowseEntry, BrowseKind } from './types';

type Opts = Pick<RequestOptions, 'fetch' | 'signal' | 'wholeLibrary'>;

export const browse = {
	/** Every entry of one kind with its visible book count. 404 when hidden for this user. */
	list: (kind: BrowseKind, opts?: Opts) =>
		api.get<{ items: BrowseEntry[] }>(`/browse/${kind}`, undefined, opts),
	/** Books of one entry; id "-1" is the "None" bucket. */
	books: (
		kind: BrowseKind,
		id: string | number,
		params: { page?: number; per_page?: number; sort?: BookSort | 'stored'; filter?: string } = {},
		opts?: Opts
	) => api.get<BrowseBooks>(`/browse/${kind}/${encodeURIComponent(String(id))}/books`, { ...params }, opts),
	/** Goodreads bio, photo and other books; enabled=false when Goodreads is off. */
	authorInfo: (id: string | number, opts?: Opts) =>
		api.get<AuthorInfo>(`/browse/authors/${encodeURIComponent(String(id))}/info`, undefined, opts)
};

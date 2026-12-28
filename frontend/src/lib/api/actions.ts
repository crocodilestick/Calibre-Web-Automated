// Per-book actions (cps/api/actions.py, cps/api/shelves.py, cps/api/cwa.py).
import { api, type RequestOptions } from './client';
import type {
	ConvertResult,
	EpubFixerResult,
	EreaderOptions,
	ReadStatus,
	SendResult,
	ShelfAddResult
} from './types';

type Opts = Pick<RequestOptions, 'fetch' | 'signal'>;

export const actions = {
	setRead: (id: number, status: ReadStatus) =>
		api.post<{ id: number; read_status: ReadStatus; read: boolean }>(`/books/${id}/read`, { status }),
	setArchived: (id: number, archived: boolean) =>
		api.post<{ id: number; archived: boolean }>(`/books/${id}/archive`, { archived }),
	ereaders: (bookId?: number, opts?: Opts) =>
		api.get<EreaderOptions>('/ereaders', { book_id: bookId }, opts),
	/** email: omit for the user's own addresses, else chosen/additional ones. */
	send: (id: number, body: { format: string; convert?: number; email?: string | string[] }) =>
		api.post<SendResult>(`/books/${id}/send`, body),
	convert: (id: number, from: string, to: string) =>
		api.post<ConvertResult>(`/books/${id}/convert`, { from, to }),
	epubFixer: (id: number) => api.post<EpubFixerResult>(`/books/${id}/epub-fixer`, {}),
	addToShelf: (shelfId: number, bookIds: number[]) =>
		api.post<ShelfAddResult>(`/shelves/${shelfId}/books`, { book_ids: bookIds }),
	removeFromShelf: (shelfId: number, bookId: number) =>
		api.delete<void>(`/shelves/${shelfId}/books/${bookId}`)
};

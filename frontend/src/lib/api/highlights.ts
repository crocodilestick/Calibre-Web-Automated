// Highlights made in the web reader (cps/api/reader_highlights.py). The list, with those
// from KOReader, Kobo and Readest, is koreader.bookHighlights.
import { api } from './client';
import type { Highlight } from './koreader';

export interface NewHighlight {
	/** The file being read: it decides what `cfi` refers to. */
	format: string;
	cfi: string;
	text: string;
	color: string;
	note?: string;
	chapter?: string;
	/** 0..1, how far into the book, for listing highlights in reading order. */
	fraction?: number;
}

export const highlights = {
	/** The same place again updates the highlight already there. */
	create: (bookId: number, body: NewHighlight) => api.post<Highlight>(`/books/${bookId}/highlights`, body),
	update: (id: number, body: { color?: string; note?: string }) =>
		api.patch<{ id: number; color: string | null; note: string | null }>(`/highlights/${id}`, body),
	remove: (id: number) => api.delete<void>(`/highlights/${id}`),
	/** Undoes remove(). */
	restore: (id: number) => api.patch<unknown>(`/highlights/${id}`, { restore: true })
};

// Books people wait for: not out yet, or not on any download source yet (cps/api/upcoming.py).
import { api } from './client';
import type { SourceKind } from './sources';

type Opts = { fetch?: typeof fetch; signal?: AbortSignal };

export interface UpcomingBook {
	id: number;
	title: string;
	authors: string[];
	/** ISO 639-2; null when any language will do. */
	language: string | null;
	kind: SourceKind;
	series: string | null;
	series_index: string | null;
	cover: string | null;
	/** YYYY-MM-DD */
	release_date: string | null;
	/** Only the year is known. */
	date_rough: boolean;
	/** 'typed', 'out' (someone said it is out already), a provider's id, or null when nobody knows. */
	date_source: string | null;
	date_source_name: string | null;
	out: boolean;
	next_try: string | null;
	last_try: string | null;
	tries: number;
	/** There is a download source to search. */
	searchable: boolean;
}

/** One person's place on the list. */
export interface UpcomingEntry {
	id: number;
	state: 'waiting_approval' | 'looking' | 'queued' | 'downloading' | 'transferring' | 'importing' | 'declined';
	/** What the admin who declined it wrote. */
	reason: string | null;
	book: UpcomingBook;
	send_to_ereader: boolean;
	created_at: string;
}

export interface UpcomingList {
	items: UpcomingEntry[];
	needs_approval: boolean;
	can_send_to_ereader: boolean;
	auto_send: boolean;
	requested_shelf: boolean;
}

/** A book the metadata providers know. */
export interface UpcomingFound {
	title: string;
	authors: string[];
	cover: string | null;
	series: string | null;
	series_index: string | null;
	language: string | null;
	isbns: string[];
	provider: string;
	provider_name: string;
	provider_id: string;
	release_date: string | null;
	date_rough: boolean;
	out: boolean;
	in_library: number | null;
}

export type UpcomingWanted = { title: string; authors: string[] } & Partial<
	Pick<UpcomingFound, 'cover' | 'series' | 'series_index' | 'language' | 'isbns' | 'provider' | 'provider_id' | 'release_date' | 'date_rough'>
> & {
		/** The provider the date came from; leave it out for a typed date. */
		date_source?: string;
		/** Out already, but no source has it. */
		out?: boolean;
		note?: string;
		send_to_ereader?: boolean;
		force?: boolean;
		/** The libraries it goes into; your own when left out. */
		libraries?: number[];
	};

export interface AdminUpcomingBook extends UpcomingBook {
	last_error: string | null;
	/** A find that may be the book: "Is this it?" */
	candidate: {
		title: string;
		authors: string[];
		format: string | null;
		size: string | null;
		reason: string;
		found_at: string;
		source: string;
	} | null;
	people: { id: number; state: UpcomingEntry['state']; user: { id: number; name: string } }[];
}

export const upcoming = {
	list: (o: Opts = {}) => api.get<UpcomingList>('/upcoming', undefined, o),
	lookup: (q: string, language?: string) =>
		api.post<{ items: UpcomingFound[]; asked: string[]; answered: boolean }>('/upcoming/lookup', { q, language }),
	add: (book: UpcomingWanted) => api.post<{ entry: UpcomingEntry; duplicate: boolean }>('/upcoming', book),
	/** null goes back to what the providers say. */
	setDate: (id: number, release_date: string | null) => api.patch<UpcomingEntry>(`/upcoming/${id}`, { release_date }),
	cancel: (id: number) => api.delete<void>(`/upcoming/${id}`),
	all: (o: Opts = {}) => api.get<{ items: AdminUpcomingBook[] }>('/admin/upcoming', undefined, o),
	searchNow: (bookId: number) => api.post<AdminUpcomingBook>(`/admin/upcoming/${bookId}/search`),
	answer: (bookId: number, yes: boolean) => api.post<AdminUpcomingBook>(`/admin/upcoming/${bookId}/answer`, { yes })
};

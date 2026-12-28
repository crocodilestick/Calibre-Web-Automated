// Online metadata lookup for the edit page (cps/api/metadata.py).
import { api } from './client';

export interface MetadataProvider {
	id: string;
	name: string;
	/** The user's own toggle (stored in their view settings). */
	active: boolean;
	/** False when an admin turned the provider off for everyone. */
	globally_enabled: boolean;
}

export interface MetadataResult {
	id: string;
	title: string;
	authors: string[];
	/** HTML. */
	description: string;
	publisher: string | null;
	publishedDate: string | null;
	tags: string[];
	/** 0-5 stars as the provider reports it (the library stores 0-10). */
	rating: number;
	series: string | null;
	series_index: number | null;
	/** ISO 639-2 codes resolved from what the provider sent. */
	languages: string[];
	language_names: string[];
	identifiers: Record<string, string>;
	cover_url: string | null;
	url: string | null;
	source: { id: string; name: string; link: string };
	provider: string;
}

export interface MetadataSearchResponse {
	query: string;
	providers: string[];
	failed: string[];
	/** providers whose site answered with a bot check */
	blocked: string[];
	results: MetadataResult[];
}

/** What a fetch can change, as the change log names it (cps/metadata_match.py FIELDS). */
export type FetchedField =
	| 'title' | 'authors' | 'description' | 'cover' | 'publisher' | 'published_date'
	| 'series' | 'tags' | 'rating' | 'identifiers';

/** Text, a list for authors and tags, a series, 0-10 for a rating, identifiers by type, or
 *  whether there is a cover. */
export type FetchedValue =
	| string | number | boolean | null | string[]
	| { name: string; index: string }
	| Record<string, string>;

export interface FetchedChange {
	field: FetchedField;
	old: FetchedValue;
	/** A long description is cut to a preview; the book itself holds the rest. */
	new: FetchedValue;
	provider: string;
	/** Edited after the fetch, so Undo leaves it alone. */
	edited_since: boolean;
	/** The replaced cover is still kept, so Undo can bring it back. */
	kept_cover: boolean;
}

export interface MetadataFetch {
	id: number;
	fetched_at: string;
	providers: string[];
	changes: FetchedChange[];
}

export const metadata = {
	/** What automatic fetching last changed on this book, or null. */
	fetched: (bookId: number) => api.get<{ fetch: MetadataFetch | null }>(`/books/${bookId}/metadata-fetch`),
	/** Put it back, or only some fields. `kept`: fields left alone because they were edited since. */
	undoFetch: (bookId: number, id: number, fields?: FetchedField[]) =>
		api.post<{ kept: FetchedField[] }>(`/books/${bookId}/metadata-fetch/undo`, { id, ...(fields ? { fields } : {}) }),
	providers: () => api.get<{ providers: MetadataProvider[] }>('/metadata/providers'),
	setProvider: (id: string, active: boolean) =>
		api.patch<MetadataProvider>(`/metadata/providers/${encodeURIComponent(id)}`, { active }),
	/** `language`: the book's language code; Kobo searches that country's store (#1427). */
	search: (query: string, providers?: string[], language?: string) =>
		api.post<MetadataSearchResponse>('/metadata/search', {
			query,
			...(providers ? { providers } : {}),
			...(language ? { language } : {})
		})
};

// The announced next books in the series you own (cps/api/series_news.py).
import { api } from './client';

type Opts = { fetch?: typeof fetch; signal?: AbortSignal };

export type SeriesWhich = 'all' | 'read' | 'follow';

export interface NextInSeries {
	id: number;
	title: string;
	authors: string[];
	cover: string | null;
	series: { id: number; name: string };
	position: number;
	/** Of the books you have; null when they differ or don't say. */
	language: string | null;
	provider: string;
	provider_id: string;
	/** YYYY-MM-DD */
	release_date: string | null;
	/** Only the year is known. */
	date_rough: boolean;
	/** A provider's id. */
	date_source: string | null;
	out: boolean;
	/** Announced since you last looked. */
	new: boolean;
}

export interface SeriesNews {
	items: NextInSeries[];
	which: SeriesWhich;
	/** When CWA last asked Hardcover; null before the first time. */
	checked: string | null;
	/** Admins only: Hardcover is off, has no token, or didn't answer. */
	problem: 'off' | 'token' | 'answer' | null;
}

/** One series. */
export interface NewsOfSeries {
	/** You hear about it. */
	on: boolean;
	/** CWA can ask Hardcover. */
	available: boolean;
	next: NextInSeries | null;
	/** `next` is on your Upcoming list. */
	waiting: boolean;
}

export const seriesNews = {
	list: (o: Opts = {}) => api.get<SeriesNews>('/series-news', undefined, o),
	choose: (which: SeriesWhich) => api.patch<{ which: SeriesWhich }>('/series-news', { which }),
	seen: () => api.patch<{ which: SeriesWhich }>('/series-news', { seen: true }),
	hide: (id: number) => api.put<void>(`/series-news/${id}/hidden`),
	unhide: (id: number) => api.delete<void>(`/series-news/${id}/hidden`),
	of: (seriesId: number | string, o: Opts = {}) => api.get<NewsOfSeries>(`/series-news/series/${seriesId}`, undefined, o),
	follow: (seriesId: number | string, on: boolean) => api.put<NewsOfSeries>(`/series-news/series/${seriesId}`, { on })
};

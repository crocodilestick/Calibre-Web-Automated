// "Your year in books" (cps/api/recap.py): one user's year, from data CWA already keeps.
import { api } from './client';

type Opts = { fetch?: typeof fetch };

export interface RecapBook {
	id: number;
	title: string;
	authors: string[];
	series: string | null;
	series_index: number | null;
	language: string | null;
	/** calibre 9's page count, when counted. */
	pages: number | null;
	/** Year of publication, when known. */
	published: number | null;
	/** YYYY-MM-DD, the day the book was marked read (reader's time zone). */
	finished: string;
	cover_url: string | null;
	cover_srcset: string | null;
}

export interface RecapCount {
	name: string;
	count: number;
}

export interface Recap {
	year: number;
	/** Years that have finished books, newest first; always holds the current year. */
	years: number[];
	user: { name: string };
	finished: {
		count: number;
		pages: number;
		pages_known: number;
		books: RecapBook[];
	};
	/** Books finished per month, January first. */
	months: number[];
	pages_by_month: number[];
	/** Reader opens, downloads and sends per month. */
	activity_months: number[];
	busiest_month: number | null;
	/** 0 = Monday. */
	busiest_weekday: number | null;
	top_authors: RecapCount[];
	authors_count: number;
	top_tags: RecapCount[];
	series: RecapCount[];
	languages: RecapCount[];
	longest: RecapBook | null;
	shortest: RecapBook | null;
	oldest: RecapBook | null;
	first: RecapBook | null;
	last: RecapBook | null;
	active_days: number;
	/** YYYY-MM-DD to the number of things recorded that day. */
	calendar: Record<string, number>;
	streak: { days: number; from: string | null; to: string | null };
	highlights: number;
	/** Minutes a Kobo reported, or null without one. */
	kobo_minutes: number | null;
}

/** year is null outside recap season (December and January). */
export interface RecapTeaser {
	year: number | null;
	count: number;
}

export const recap = {
	teaser: (opts: Opts = {}) => api.get<RecapTeaser>('/recap/teaser', { tz: new Date().getTimezoneOffset() }, opts),
	get: (year: number | null, opts: Opts = {}) =>
		api.get<Recap>('/recap', { year: year ?? undefined, tz: new Date().getTimezoneOffset() }, opts)
};

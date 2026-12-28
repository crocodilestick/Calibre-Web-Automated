// "My reading" (cps/api/reading_stats.py): one person's own hours, streak and goal.
import { api } from './client';

type Opts = { fetch?: typeof fetch };

export type ReadingSource = 'web' | 'readest' | 'koreader' | 'kobo';

export interface ReadingBook {
	id: number;
	title: string;
	authors: string[];
	cover_url: string | null;
	cover_srcset: string | null;
	seconds: number;
	sittings: number;
	/** YYYY-MM-DD */
	last: string;
}

/** Everything but total_seconds and undated_seconds covers the 365 days up to today. */
export interface ReadingStats {
	today: string;
	from: string;
	/** today: something was read today, so the streak is safe. */
	streak: { current: number; today: boolean; longest: number; from: string | null; to: string | null };
	/** Seconds per day from Monday; before is last week up to the same weekday. */
	week: { days: number[]; seconds: number; before: number };
	/** YYYY-MM-DD to seconds; 0 for a day with reading but no time known. */
	days: Record<string, number>;
	/** Seconds by weekday (Monday first) and hour. */
	clock: number[][];
	months: { month: string; seconds: number; finished: number }[];
	sources: { source: ReadingSource; seconds: number }[];
	tags: { name: string; seconds: number }[];
	books: ReadingBook[];
	year_seconds: number;
	sittings: number;
	/** All time, undated_seconds included. */
	total_seconds: number;
	/** What a Kobo counted before CWA kept sessions. */
	undated_seconds: number;
	/** year_share: how much of the year has passed, 0 to 1. */
	goal: { year: number; books: number | null; finished: number; year_share: number };
}

export const reading = {
	stats: (opts: Opts = {}) =>
		api.get<ReadingStats>(
			'/reading-stats',
			{ zone: Intl.DateTimeFormat().resolvedOptions().timeZone, tz: new Date().getTimezoneOffset() },
			opts
		),
	setGoal: (books: number | null) => api.put<{ books: number | null }>('/reading-stats/goal', { books })
};

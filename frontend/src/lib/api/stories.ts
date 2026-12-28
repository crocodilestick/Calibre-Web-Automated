// Web stories followed from their link (cps/api/web_stories.py). Only there while the FanFicFare plugin is on.
import { api } from './client';

type Opts = { fetch?: typeof fetch; signal?: AbortSignal };

export interface Story {
	id: number;
	url: string;
	/** Empty until the site was read. */
	title: string;
	authors: string;
	site: string;
	chapters: number | null;
	/** The author marked it complete. */
	finished: boolean;
	state: 'waiting' | 'importing' | 'following' | 'paused' | 'failed';
	/** Queued or being read right now. */
	busy: boolean;
	/** 0 to 1 while chapters download. */
	progress: number | null;
	error: string | null;
	/** "adult": the site asks whether the reader is an adult. */
	error_code: string | null;
	book_id: number | null;
	added_by: string;
	mine: boolean;
	checked_at: string | null;
	updated_at: string | null;
	next_check: string | null;
}

export interface StoryList {
	items: Story[];
	/** The background worker that downloads is running. */
	worker: boolean;
}

export const stories = {
	list: (o: Opts = {}) => api.get<StoryList>('/stories', undefined, o),
	add: (url: string, libraries?: number[]) => api.post<Story>('/stories', { url, libraries }),
	check: (id: number, adult = false) => api.post<Story>(`/stories/${id}/check`, { adult }),
	pause: (id: number, paused: boolean) => api.post<Story>(`/stories/${id}/pause`, { paused }),
	remove: (id: number) => api.delete<void>(`/stories/${id}`)
};

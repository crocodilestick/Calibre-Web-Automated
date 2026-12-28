import { api, type RequestOptions } from './client';
import { unescapeHtml } from '../html-text';
import type { TaskItem } from './types';

type Opts = Pick<RequestOptions, 'fetch' | 'signal'>;

export const TASK_STAT = { waiting: 0, failed: 1, started: 2, finished: 3, ended: 4, cancelled: 5 } as const;

export const tasks = {
	/** The current user's background tasks (admins see everyone's). */
	list: (opts?: Opts) => api.get<{ items: TaskItem[] }>('/tasks', undefined, opts).then((r) => r.items),
	/** Waiting or started: the list should keep refreshing. */
	isActive: (task: TaskItem) => task.stat === TASK_STAT.waiting || task.stat === TASK_STAT.started,
	/** 0..100 parsed from the "42 %" label. */
	percent: (task: TaskItem) => Math.max(0, Math.min(100, parseInt(task.progress, 10) || 0))
};

/** A piece of a task message: plain text, or a book title linking to its page. */
export interface TaskMessagePart {
	text: string;
	bookId?: number;
}


/** The server writes task messages as HTML for the classic task page ('<a href="/book/25">Dune</a>
 * send to eReader', titles HTML-escaped). Split one into text and book links; drop any other tag. */
export function taskMessageParts(message: string): TaskMessagePart[] {
	const parts: TaskMessagePart[] = [];
	const link = /<a\s+href="[^"]*\/book\/(\d+)"[^>]*>([\s\S]*?)<\/a>/gi;
	const plain = (raw: string) => {
		const text = unescapeHtml(raw.replace(/<[^>]*>/g, ''));
		if (text) parts.push({ text });
	};
	let last = 0;
	for (const m of message.matchAll(link)) {
		plain(message.slice(last, m.index));
		parts.push({ text: unescapeHtml(m[2].replace(/<[^>]*>/g, '')), bookId: Number(m[1]) });
		last = (m.index ?? 0) + m[0].length;
	}
	plain(message.slice(last));
	return parts;
}

// The Tasks page shows two lists, book downloads and background tasks. This puts both in one
// shape, so the page can search, filter, sort and hide them the same way.
import { TASK_STAT, taskMessageParts, type BookDownload, type TaskItem } from '$api';
import { requestLabel, requestName } from '$lib/downloads';
import { fold } from '$lib/search/query';

export type Progress = 'active' | 'done' | 'failed';
export type TaskFilter = 'all' | Progress | 'hidden';
export type TaskSort = 'newest' | 'oldest' | 'title' | 'status';

export const TASK_SORTS: { value: TaskSort; label: string }[] = [
	{ value: 'newest', label: 'Newest first' },
	{ value: 'oldest', label: 'Oldest first' },
	{ value: 'title', label: 'Title A to Z' },
	{ value: 'status', label: 'Failed first' }
];

export interface TaskRow<T> {
	/** What a hidden row is remembered by. */
	key: string;
	item: T;
	title: string;
	user: string;
	progress: Progress;
	/** Everything the search looks at, folded. */
	text: string;
}

export function downloadRow(d: BookDownload): TaskRow<BookDownload> {
	return {
		key: `download:${d.id}`,
		item: d,
		title: requestName(d),
		user: d.user.name,
		progress: d.state === 'in_library' ? 'done' : ['failed', 'declined', 'cancelled'].includes(d.state) ? 'failed' : 'active',
		text: fold([requestName(d), ...d.authors, d.source?.name, d.user.name, requestLabel(d), d.error].join(' '))
	};
}

export function taskRow(t: TaskItem): TaskRow<TaskItem> {
	const message = taskMessageParts(t.taskMessage)
		.map((p) => p.text)
		.join('');
	return {
		key: `task:${t.task_id}`,
		item: t,
		title: message,
		user: t.user,
		progress:
			t.stat === TASK_STAT.finished ? 'done' : t.stat === TASK_STAT.waiting || t.stat === TASK_STAT.started ? 'active' : 'failed',
		text: fold([message, t.recipient, t.user, t.status, t.error].join(' '))
	};
}

/** The rows matching every word of the search, and the person when one is chosen. */
export function searchRows<T>(rows: TaskRow<T>[], query: string, user = ''): TaskRow<T>[] {
	const words = fold(query).split(/\s+/).filter(Boolean);
	return rows.filter((r) => (!user || r.user === user) && words.every((w) => r.text.includes(w)));
}

export function filterRows<T>(rows: TaskRow<T>[], filter: TaskFilter, hidden: ReadonlySet<string>): TaskRow<T>[] {
	if (filter === 'hidden') return rows.filter((r) => hidden.has(r.key));
	return rows.filter((r) => !hidden.has(r.key) && (filter === 'all' || r.progress === filter));
}

const URGENCY: Record<Progress, number> = { failed: 0, active: 1, done: 2 };

/** ``rows`` come newest first. */
export function sortRows<T>(rows: TaskRow<T>[], sort: TaskSort): TaskRow<T>[] {
	if (sort === 'oldest') return [...rows].reverse();
	if (sort === 'title') return [...rows].sort((a, b) => a.title.localeCompare(b.title, undefined, { sensitivity: 'base', numeric: true }));
	if (sort === 'status') return [...rows].sort((a, b) => URGENCY[a.progress] - URGENCY[b.progress]);
	return rows;
}

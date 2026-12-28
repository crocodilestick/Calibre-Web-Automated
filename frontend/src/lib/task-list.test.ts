import { describe, expect, it } from 'vitest';
import type { BookDownload, TaskItem } from '$api';
import { downloadRow, filterRows, searchRows, sortRows, taskRow } from './task-list';

const download = (id: number, title: string, state: BookDownload['state'], more: Partial<BookDownload> = {}) =>
	downloadRow({
		id, title, state, authors: ['Jane Austen'], source: { id: 's', name: 'Shelfmark' }, item_id: String(id),
		user: { id: 1, name: 'jack' }, error: null, progress: null, ...more
	} as BookDownload);
const task = (task_id: string, taskMessage: string, stat: number, more: Partial<TaskItem> = {}) =>
	taskRow({ task_id, taskMessage, stat, status: '', progress: '0 %', user: 'jack', error: null, ...more } as TaskItem);

// Newest first, as the page gets them.
const rows = [
	download(5, 'Red God', 'looking'),
	download(4, 'Persuasion', 'failed', { error: 'Shelfmark no longer knows this download' }),
	download(3, 'Emma', 'in_library', { user: { id: 2, name: 'devtest' } }),
	download(2, 'Señor Smith', 'declined'),
	download(1, 'Dune', 'in_review')
];
const none = new Set<string>();
const ids = (list: { key: string }[]) => list.map((r) => Number(r.key.split(':')[1]));

describe('task list', () => {
	it('sorts every state into in progress, done or failed', () => {
		expect(rows.map((r) => r.progress)).toEqual(['active', 'failed', 'done', 'failed', 'active']);
		expect(download(6, 'Ulysses', 'cancelled').progress).toBe('failed');
		expect([0, 1, 2, 3, 4, 5].map((stat) => task('a', 'Convert', stat).progress)).toEqual([
			'active', 'failed', 'active', 'done', 'failed', 'failed'
		]);
	});

	it('finds every word, in any field, without caring for case or accents', () => {
		expect(ids(searchRows(rows, 'austen EMMA'))).toEqual([3]);
		expect(ids(searchRows(rows, 'senor'))).toEqual([2]);
		expect(ids(searchRows(rows, 'no longer'))).toEqual([4]);
		expect(ids(searchRows(rows, '  '))).toEqual([5, 4, 3, 2, 1]);
		expect(ids(searchRows(rows, '', 'devtest'))).toEqual([3]);
	});

	it('searches the text of a background task, not its HTML', () => {
		const t = task('job-1', 'Send: <a href="/book/25">Tom &amp; Jerry</a>', 3, { recipient: 'me@kindle.com' });
		expect(t.title).toBe('Send: Tom & Jerry');
		expect(searchRows([t], 'jerry kindle')).toHaveLength(1);
		expect(searchRows([t], 'href')).toHaveLength(0);
	});

	it('keeps hidden rows out of every filter but Hidden', () => {
		const hidden = new Set(['download:4', 'download:3']);
		expect(ids(filterRows(rows, 'all', hidden))).toEqual([5, 2, 1]);
		expect(ids(filterRows(rows, 'failed', hidden))).toEqual([2]);
		expect(ids(filterRows(rows, 'hidden', hidden))).toEqual([4, 3]);
		expect(ids(filterRows(rows, 'done', none))).toEqual([3]);
	});

	it('sorts, newest first within a status', () => {
		expect(ids(sortRows(rows, 'newest'))).toEqual([5, 4, 3, 2, 1]);
		expect(ids(sortRows(rows, 'oldest'))).toEqual([1, 2, 3, 4, 5]);
		expect(ids(sortRows(rows, 'title'))).toEqual([1, 3, 4, 5, 2]);
		expect(ids(sortRows(rows, 'status'))).toEqual([4, 2, 5, 1, 3]);
	});
});

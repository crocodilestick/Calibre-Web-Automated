import { describe, expect, it, vi } from 'vitest';
import { TASK_STAT, taskMessageParts, tasks } from './tasks';
import type { TaskItem } from './types';

const task = (over: Partial<TaskItem>): TaskItem =>
	({ task_id: '1', status: '', stat: 0, taskMessage: '', progress: '0 %', user: 'a', is_cancellable: false, error: null, ...over }) as TaskItem;

describe('tasks helpers', () => {
	it('isActive only for waiting and started', () => {
		const active = Object.values(TASK_STAT).filter((stat) => tasks.isActive(task({ stat })));
		expect(active).toEqual([TASK_STAT.waiting, TASK_STAT.started]);
	});

	it('percent parses and clamps the label', () => {
		expect(tasks.percent(task({ progress: '42 %' }))).toBe(42);
		expect(tasks.percent(task({ progress: '100 %' }))).toBe(100);
		expect(tasks.percent(task({ progress: '150 %' }))).toBe(100);
		expect(tasks.percent(task({ progress: '-5 %' }))).toBe(0);
		expect(tasks.percent(task({ progress: '' }))).toBe(0);
		expect(tasks.percent(task({ progress: 'n/a' }))).toBe(0);
	});

	it('list unwraps items', async () => {
		const items = [task({})];
		const fetch = vi.fn().mockResolvedValue(new Response(JSON.stringify({ items }), { status: 200 }));
		await expect(tasks.list({ fetch })).resolves.toEqual(items);
		expect(fetch.mock.calls[0][0]).toBe('/api/v1/tasks');
	});
});

describe('taskMessageParts', () => {
	it('turns the classic book link into a link part', () => {
		expect(taskMessageParts('<a href="/book/25">Chapterhouse: Dune</a> send to eReader')).toEqual([
			{ text: 'Chapterhouse: Dune', bookId: 25 },
			{ text: ' send to eReader' }
		]);
	});

	it('unescapes titles and drops other tags', () => {
		expect(taskMessageParts('<a href="/cwa/book/7">Tom &amp; Jerry&#x27;s &lt;3</a> <b>x</b>')).toEqual([
			{ text: "Tom & Jerry's <3", bookId: 7 },
			{ text: ' x' }
		]);
		expect(taskMessageParts('Dune &quot;Deluxe&quot; send to E-Reader')).toEqual([{ text: 'Dune "Deluxe" send to E-Reader' }]);
	});

	it('leaves plain text alone', () => {
		expect(taskMessageParts('Upload done, processing')).toEqual([{ text: 'Upload done, processing' }]);
		expect(taskMessageParts('')).toEqual([]);
	});
});


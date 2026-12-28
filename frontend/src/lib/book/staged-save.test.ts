import { describe, expect, it, vi } from 'vitest';
import type { BookDetail } from '$api';
import { saveStaged } from './staged-save';

const book = (title: string) => ({ id: 1, title, cover_url: '/c' }) as unknown as BookDetail;

describe('saveStaged', () => {
	it('saves fields, then the staged cover', async () => {
		const order: string[] = [];
		const update = vi.fn(async () => (order.push('fields'), book('A')));
		const setCover = vi.fn(async () => (order.push('cover'), book('A+cover')));
		const r = await saveStaged({ fields: { title: 'A' }, cover: 'https://x/c.jpg' }, { update, setCover });
		expect(order).toEqual(['fields', 'cover']);
		expect(setCover).toHaveBeenCalledWith('https://x/c.jpg');
		expect(r).toEqual({ ok: true, book: book('A+cover'), coverSaved: true });
	});

	it('saves only the cover when no field changed', async () => {
		const update = vi.fn();
		const setCover = vi.fn(async () => book('B'));
		const r = await saveStaged({ fields: {}, cover: 'https://x/c.jpg' }, { update, setCover });
		expect(update).not.toHaveBeenCalled();
		expect(r).toMatchObject({ ok: true, coverSaved: true });
	});

	it('never touches the cover when the fields fail', async () => {
		const setCover = vi.fn();
		const r = await saveStaged(
			{ fields: { title: 'A' }, cover: 'https://x/c.jpg' },
			{ update: async () => Promise.reject(new Error('db')), setCover }
		);
		expect(setCover).not.toHaveBeenCalled();
		expect(r).toMatchObject({ ok: false, stage: 'fields' });
	});

	it('reports a cover failure after the fields saved', async () => {
		const r = await saveStaged(
			{ fields: { title: 'A' }, cover: 'https://x/c.jpg' },
			{ update: async () => book('A'), setCover: async () => Promise.reject(new Error('404')) }
		);
		expect(r).toMatchObject({ ok: false, stage: 'cover', book: book('A') });
	});

	it('does nothing without a cover or fields', async () => {
		const update = vi.fn();
		const setCover = vi.fn();
		const r = await saveStaged({ fields: null, cover: null }, { update, setCover });
		expect(update).not.toHaveBeenCalled();
		expect(setCover).not.toHaveBeenCalled();
		expect(r).toEqual({ ok: true, book: null, coverSaved: false });
	});
});

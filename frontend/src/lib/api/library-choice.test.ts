import { beforeEach, describe, expect, it, vi } from 'vitest';

const stored = new Map<string, string>();
vi.stubGlobal('localStorage', {
	getItem: (k: string) => stored.get(k) ?? null,
	setItem: (k: string, v: string) => void stored.set(k, v),
	removeItem: (k: string) => void stored.delete(k)
});

async function fresh() {
	vi.resetModules();
	return { ...(await import('./library-choice')), ...(await import('./client')) };
}

function ok() {
	return vi.fn<typeof fetch>(async () => new Response('{}', { status: 200 }));
}
const sent = (f: ReturnType<typeof ok>) =>
	(f.mock.calls[0][1]?.headers as Record<string, string>)['X-CWA-Library'];

describe('library choice', () => {
	beforeEach(() => stored.clear());

	it('is remembered, and cleared for your own library', async () => {
		(await fresh()).chooseLibrary(7);
		const again = await fresh();
		expect(again.chosenLibrary()).toBe(7);
		again.chooseLibrary('all');
		expect((await fresh()).chosenLibrary()).toBe('all');
		again.chooseLibrary(null);
		expect(stored.size).toBe(0);
	});

	it('ignores a broken stored value', async () => {
		stored.set('cwa-library', 'nonsense');
		expect((await fresh()).chosenLibrary()).toBeNull();
	});

	it('forgets a library the account cannot choose', async () => {
		const m = await fresh();
		m.chooseLibrary(7);
		expect(m.forgetMissingLibrary([{ id: 7 }])).toBe(7);
		expect(m.forgetMissingLibrary([{ id: 8 }])).toBeNull();
		expect(stored.size).toBe(0);
		m.chooseLibrary('all');
		expect(m.forgetMissingLibrary([])).toBe('all');
	});

	it('goes with reads, except where every book is asked for', async () => {
		const m = await fresh();
		m.chooseLibrary(7);
		let f = ok();
		await m.api.get('/books', undefined, { fetch: f });
		expect(sent(f)).toBe('7');
		f = ok();
		await m.api.get('/books', undefined, { fetch: f, wholeLibrary: true });
		expect(sent(f)).toBe('all');
		m.chooseLibrary(null);
		f = ok();
		await m.api.get('/books', undefined, { fetch: f });
		expect(sent(f)).toBeUndefined(); // the server shows the account's own library
	});
});

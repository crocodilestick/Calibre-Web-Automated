import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ApiError, NetworkError, api, buildQuery, request, resetCsrf } from './client';

function json(status: number, body: unknown, statusText = ''): Response {
	return new Response(JSON.stringify(body), {
		status,
		statusText,
		headers: { 'Content-Type': 'application/json' }
	});
}

type Call = [string, RequestInit];

/** The error a request rejects with. */
async function rejection(promise: Promise<unknown>): Promise<ApiError> {
	try {
		await promise;
	} catch (e) {
		return e as ApiError;
	}
	throw new Error('expected the request to fail');
}

/** A typed fetch mock that answers by URL. */
function mockFetch(handler: (url: string) => Response) {
	return vi.fn<typeof fetch>(async (input) => handler(String(input)));
}

describe('buildQuery', () => {
	it('returns an empty string for nothing', () => {
		expect(buildQuery()).toBe('');
		expect(buildQuery({})).toBe('');
		expect(buildQuery({ a: null, b: undefined, c: '' })).toBe('');
	});

	it('encodes scalars and repeats array keys', () => {
		expect(buildQuery({ q: 'a b&c', page: 2, flag: true, off: false, tag: [1, 'x'] })).toBe(
			'?q=a+b%26c&page=2&flag=true&off=false&tag=1&tag=x'
		);
	});

	it('keeps 0 and drops empty arrays', () => {
		expect(buildQuery({ n: 0, tag: [] })).toBe('?n=0');
	});
});

describe('request', () => {
	beforeEach(() => resetCsrf());
	afterEach(() => vi.unstubAllGlobals());

	it('GETs without a CSRF token and parses JSON', async () => {
		const fetch = vi.fn().mockResolvedValue(json(200, { ok: 1 }));
		await expect(api.get('/books', { page: 2 }, { fetch })).resolves.toEqual({ ok: 1 });
		expect(fetch).toHaveBeenCalledTimes(1);
		const [url, init] = fetch.mock.calls[0] as Call;
		expect(url).toBe('/api/v1/books?page=2');
		expect(init.method).toBe('GET');
		expect(init.credentials).toBe('same-origin');
		expect(init.headers).not.toHaveProperty('X-CSRFToken');
	});

	it('uses the global fetch when none is passed', async () => {
		const fetch = vi.fn().mockResolvedValue(json(200, []));
		vi.stubGlobal('fetch', fetch);
		await request('/x');
		expect(fetch).toHaveBeenCalledWith('/api/v1/x', expect.any(Object));
	});

	describe('when no answer comes back', () => {
		beforeEach(() => vi.useFakeTimers());
		afterEach(() => vi.useRealTimers());
		const lost = () => new TypeError('Failed to fetch');

		it('asks again for a read', async () => {
			const fetch = vi.fn().mockRejectedValueOnce(lost()).mockResolvedValue(json(200, { ok: 1 }));
			const got = api.get('/books/1', undefined, { fetch });
			await vi.runAllTimersAsync();
			await expect(got).resolves.toEqual({ ok: 1 });
			expect(fetch).toHaveBeenCalledTimes(2);
		});

		it('gives up after three tries with a NetworkError', async () => {
			const fetch = vi.fn().mockRejectedValue(lost());
			const got = rejection(api.get('/books/1', undefined, { fetch }));
			await vi.runAllTimersAsync();
			expect(await got).toBeInstanceOf(NetworkError);
			expect(fetch).toHaveBeenCalledTimes(3);
		});

		it('sends a write once', async () => {
			const fetch = vi.fn(async (input: RequestInfo | URL) => {
				if (String(input).endsWith('/auth/csrf')) return json(200, { csrf_token: 't' });
				throw lost();
			});
			const got = rejection(api.post('/shelves', {}, { fetch }));
			await vi.runAllTimersAsync();
			expect(await got).toBeInstanceOf(NetworkError);
			expect(fetch.mock.calls.filter(([url]) => String(url).endsWith('/shelves'))).toHaveLength(1);
		});

		it('does not retry a cancelled request', async () => {
			const stop = new AbortController();
			const fetch = vi.fn().mockRejectedValue(lost());
			const got = rejection(api.get('/books/1', undefined, { fetch, signal: stop.signal }));
			await vi.advanceTimersByTimeAsync(10);
			stop.abort();
			await vi.runAllTimersAsync();
			expect((await got).name).toBe('AbortError');
			expect(fetch).toHaveBeenCalledTimes(1);
		});
	});

	it('returns undefined for 204', async () => {
		const fetch = vi.fn().mockResolvedValue(new Response(null, { status: 204 }));
		await expect(request('/x', { fetch })).resolves.toBeUndefined();
	});

	it('fetches the CSRF token once and sends it with JSON bodies', async () => {
		const fetch = mockFetch((url) =>
			url.endsWith('/auth/csrf') ? json(200, { csrf_token: 'tok' }) : json(200, { done: true })
		);
		await api.post('/a', { x: 1 }, { fetch });
		await api.delete('/b', { fetch });
		const calls = fetch.mock.calls as unknown as Call[];
		expect(calls.map((c) => c[0])).toEqual(['/api/v1/auth/csrf', '/api/v1/a', '/api/v1/b']);
		const post = calls[1][1];
		expect(post.method).toBe('POST');
		expect(post.body).toBe('{"x":1}');
		expect(post.headers).toMatchObject({ 'X-CSRFToken': 'tok', 'Content-Type': 'application/json' });
		expect(calls[2][1].headers).toMatchObject({ 'X-CSRFToken': 'tok' });
	});

	it('shares one CSRF request between concurrent writes', async () => {
		const fetch = mockFetch((url) =>
			url.endsWith('/auth/csrf') ? json(200, { csrf_token: 'tok' }) : json(200, {})
		);
		await Promise.all([api.post('/a', {}, { fetch }), api.patch('/b', {}, { fetch })]);
		const csrfCalls = (fetch.mock.calls as unknown as Call[]).filter((c) => c[0].endsWith('/auth/csrf'));
		expect(csrfCalls).toHaveLength(1);
	});

	it('caches an empty token (CSRF disabled server side) instead of refetching it', async () => {
		const fetch = mockFetch((url) =>
			url.endsWith('/auth/csrf') ? json(200, { csrf_token: '' }) : json(200, {})
		);
		await api.post('/a', {}, { fetch });
		await api.post('/a', {}, { fetch });
		expect(fetch).toHaveBeenCalledTimes(3);
	});

	it('passes FormData through without a JSON content type', async () => {
		const fetch = mockFetch((url) =>
			url.endsWith('/auth/csrf') ? json(200, { csrf_token: 't' }) : json(200, {})
		);
		const form = new FormData();
		form.append('file', 'x');
		await api.post('/upload', form, { fetch });
		const init = (fetch.mock.calls as unknown as Call[])[1][1];
		expect(init.body).toBe(form);
		expect(init.headers).not.toHaveProperty('Content-Type');
	});

	it('refetches the token and retries once on a CSRF 400', async () => {
		let token = 0;
		let writes = 0;
		const fetch = mockFetch((url) => {
			if (url.endsWith('/auth/csrf')) return json(200, { csrf_token: `t${++token}` });
			return ++writes === 1
				? json(400, { error: { code: 'bad_request', message: 'The CSRF token has expired.' } })
				: json(200, { saved: true });
		});
		await expect(api.post('/a', {}, { fetch })).resolves.toEqual({ saved: true });
		const calls = fetch.mock.calls as unknown as Call[];
		expect(calls.map((c) => c[0])).toEqual([
			'/api/v1/auth/csrf',
			'/api/v1/a',
			'/api/v1/auth/csrf',
			'/api/v1/a'
		]);
		expect(calls[3][1].headers).toMatchObject({ 'X-CSRFToken': 't2' });
	});

	it('gives up after one CSRF retry', async () => {
		const fetch = mockFetch((url) =>
			url.endsWith('/auth/csrf')
				? json(200, { csrf_token: 't' })
				: json(400, { error: { code: 'bad_request', message: 'CSRF token missing' } })
		);
		const err = await rejection(api.post('/a', {}, { fetch }));
		expect(err).toBeInstanceOf(ApiError);
		expect(err.status).toBe(400);
		expect(fetch).toHaveBeenCalledTimes(4);
	});

	it('retries a csrf_failed code even when the message does not say csrf', async () => {
		let token = 0;
		let writes = 0;
		const fetch = mockFetch((url) => {
			if (url.endsWith('/auth/csrf')) return json(200, { csrf_token: `t${++token}` });
			return ++writes === 1
				? json(400, { error: { code: 'csrf_failed', message: 'The token has expired.' } })
				: json(200, { saved: true });
		});
		await expect(api.post('/a', {}, { fetch })).resolves.toEqual({ saved: true });
		expect(fetch).toHaveBeenCalledTimes(4);
	});

	it('does not retry other 400s or safe methods', async () => {
		const fetch = mockFetch((url) =>
			url.endsWith('/auth/csrf')
				? json(200, { csrf_token: 't' })
				: json(400, { error: { code: 'invalid', message: 'Name is required' } })
		);
		await expect(api.post('/a', {}, { fetch })).rejects.toMatchObject({ code: 'invalid' });
		expect(fetch).toHaveBeenCalledTimes(2);

		fetch.mockClear();
		fetch.mockResolvedValue(json(400, { error: { code: 'x', message: 'csrf' } }));
		await expect(api.get('/a', undefined, { fetch })).rejects.toBeInstanceOf(ApiError);
		expect(fetch).toHaveBeenCalledTimes(1);
	});
});

describe('ApiError mapping', () => {
	beforeEach(() => resetCsrf());

	it('uses the API error envelope', async () => {
		const fetch = vi.fn().mockResolvedValue(json(404, { error: { code: 'not_found', message: 'No such book' } }));
		const err = await rejection(api.get('/books/9', undefined, { fetch }));
		expect(err).toBeInstanceOf(ApiError);
		expect(err.name).toBe('ApiError');
		expect(err).toMatchObject({ status: 404, code: 'not_found', message: 'No such book' });
		expect(err.isNotFound).toBe(true);
		expect(err.isUnauthorized).toBe(false);
	});

	it('falls back to the status for non-JSON errors', async () => {
		const fetch = vi
			.fn()
			.mockResolvedValue(new Response('<html>', { status: 502, statusText: 'Bad Gateway' }));
		await expect(request('/x', { fetch })).rejects.toMatchObject({
			status: 502,
			code: 'http_502',
			message: 'Bad Gateway'
		});
	});

	it('falls back to a generic message without a status text', async () => {
		const fetch = vi.fn().mockResolvedValue(new Response('', { status: 401 }));
		const err = await rejection(request('/x', { fetch }));
		expect(err.message).toBe('Request failed (401)');
		expect(err.isUnauthorized).toBe(true);
	});
});

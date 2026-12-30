// Thin fetch wrapper for /api/v1.
//
// Auth is the Flask session cookie (same origin, so credentials: 'same-origin').
// Every POST/PUT/PATCH/DELETE carries X-CSRFToken: the token comes from
// GET /api/v1/auth/csrf, is cached, and is refetched once when the server rejects it
// (it is tied to the session, which changes on login and logout).

import { chosenLibrary } from './library-choice';
import { translateServer } from '../i18n';
import { root } from '../root';
import type { ApiErrorBody } from './types';

export const API_ROOT = `${root}/api/v1`;

type Fetch = typeof fetch;
type Query = Record<string, string | number | boolean | null | undefined | (string | number)[]>;

export class ApiError extends Error {
	readonly status: number;
	readonly code: string;

	constructor(status: number, code: string, message: string) {
		super(message);
		this.name = 'ApiError';
		this.status = status;
		this.code = code;
	}

	get isUnauthorized() {
		return this.status === 401;
	}

	get isNotFound() {
		return this.status === 404;
	}
}

/** No answer came back: Wi-Fi dropped, the server is down or restarting. A TypeError, as from fetch. */
export class NetworkError extends TypeError {
	constructor(cause: unknown) {
		super('The server did not answer', { cause });
		this.name = 'NetworkError';
	}
}

const SAFE_METHODS = new Set(['GET', 'HEAD', 'OPTIONS']);

let csrfToken: string | null = null;
let csrfRequest: Promise<string> | null = null;

/** Forget the cached CSRF token; call after anything that replaces the session. */
export function resetCsrf() {
	csrfToken = null;
	csrfRequest = null;
}

async function getCsrf(fetcher: Fetch): Promise<string> {
	// '' is a real answer (CSRF disabled server side), so test for null, not falsy.
	if (csrfToken !== null) return csrfToken;
	csrfRequest ??= request<{ csrf_token: string }>('/auth/csrf', { fetch: fetcher })
		.then((body) => (csrfToken = body.csrf_token))
		.finally(() => (csrfRequest = null));
	return csrfRequest;
}

/** `?a=1&b=x&b=y`; null, undefined and '' are dropped, arrays repeat the key. */
export function buildQuery(query?: Query): string {
	if (!query) return '';
	const params = new URLSearchParams();
	for (const [key, value] of Object.entries(query)) {
		if (value === null || value === undefined || value === '') continue;
		if (Array.isArray(value)) value.forEach((v) => params.append(key, String(v)));
		else params.append(key, String(value));
	}
	const qs = params.toString();
	return qs ? `?${qs}` : '';
}

export interface RequestOptions {
	method?: string;
	query?: Query;
	/** JSON-encoded unless it is FormData (uploads). */
	body?: unknown;
	/** SvelteKit's load `fetch`, so requests made during load are deduplicated. */
	fetch?: Fetch;
	signal?: AbortSignal;
	/** Let the request outlive the page (saving a place on pagehide). */
	keepalive?: boolean;
	/** Ignore the library chosen in the top bar, for editors that need every book or name. */
	wholeLibrary?: boolean;
	/** The answer is a file, not JSON. */
	blob?: boolean;
}

/** Waits before asking again after a read got no answer: long enough for Wi-Fi to come back. */
const RETRY_AFTER = [300, 1200];

/** fetch, asked again when a read gets no answer. Writes may have arrived, so they are sent once. */
async function send(fetcher: Fetch, url: string, init: RequestInit & { method: string }): Promise<Response> {
	const waits = SAFE_METHODS.has(init.method) ? RETRY_AFTER : [];
	for (let i = 0; ; i++) {
		try {
			return await fetcher(url, init);
		} catch (e) {
			// Only a TypeError is a lost connection; an AbortError is ours.
			if (!(e instanceof TypeError) || init.signal?.aborted) throw e;
			if (i >= waits.length) throw new NetworkError(e);
			await new Promise((done) => setTimeout(done, waits[i]));
			init.signal?.throwIfAborted();
		}
	}
}

async function parseError(res: Response): Promise<ApiError> {
	let body: ApiErrorBody | null = null;
	try {
		body = (await res.json()) as ApiErrorBody;
	} catch {
		// Non-JSON error (proxy page, HTML from a misrouted request).
	}
	const code = body?.error?.code ?? `http_${res.status}`;
	const message = body?.error?.message ?? (res.statusText || `Request failed (${res.status})`);
	return new ApiError(res.status, code, translateServer(message));
}

/** A CSRF rejection is a 400. The API names it csrf_failed; older pages only say so in the text. */
function isCsrfFailure(error: ApiError) {
	return error.status === 400 && (error.code === 'csrf_failed' || /csrf/i.test(error.message));
}

export async function request<T>(path: string, options: RequestOptions = {}, retried = false): Promise<T> {
	const fetcher = options.fetch ?? fetch;
	const method = (options.method ?? 'GET').toUpperCase();
	const headers: Record<string, string> = { Accept: 'application/json' };
	let body: BodyInit | undefined;

	if (options.body instanceof FormData) {
		body = options.body;
	} else if (options.body !== undefined) {
		headers['Content-Type'] = 'application/json';
		body = JSON.stringify(options.body);
	}
	if (!SAFE_METHODS.has(method)) {
		headers['X-CSRFToken'] = await getCsrf(fetcher);
	} else {
		const library = options.wholeLibrary ? 'all' : chosenLibrary();
		if (library !== null) headers['X-CWA-Library'] = String(library);
	}

	const res = await send(fetcher, `${API_ROOT}${path}${buildQuery(options.query)}`, {
		method,
		headers,
		body,
		credentials: 'same-origin',
		signal: options.signal,
		keepalive: options.keepalive
	});

	if (!res.ok) {
		const error = await parseError(res);
		if (!retried && !SAFE_METHODS.has(method) && isCsrfFailure(error)) {
			resetCsrf();
			return request<T>(path, options, true);
		}
		throw error;
	}
	if (res.status === 204) return undefined as T;
	return (await (options.blob ? res.blob() : res.json())) as T;
}

export const api = {
	get: <T>(path: string, query?: Query, opts: Omit<RequestOptions, 'query' | 'method'> = {}) =>
		request<T>(path, { ...opts, query }),
	post: <T>(path: string, body?: unknown, opts: Omit<RequestOptions, 'body' | 'method'> = {}) =>
		request<T>(path, { ...opts, method: 'POST', body }),
	put: <T>(path: string, body?: unknown, opts: Omit<RequestOptions, 'body' | 'method'> = {}) =>
		request<T>(path, { ...opts, method: 'PUT', body }),
	patch: <T>(path: string, body?: unknown, opts: Omit<RequestOptions, 'body' | 'method'> = {}) =>
		request<T>(path, { ...opts, method: 'PATCH', body }),
	delete: <T>(path: string, opts: Omit<RequestOptions, 'method'> = {}) =>
		request<T>(path, { ...opts, method: 'DELETE' })
};

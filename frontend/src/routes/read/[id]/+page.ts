import { redirect } from '@sveltejs/kit';
import { base } from '$app/paths';
import { ApiError, reader, type ReaderBook } from '$api';
import { setReader } from '$lib/reader/position';
import type { PageLoad } from './$types';

export const load: PageLoad = async ({ fetch, params, url }) => {
	const id = Number(params.id);
	const format = url.searchParams.get('format');
	try {
		const book: ReaderBook = await reader.open(id, format, { fetch });
		setReader(book.user_id);
		return { id, book, error: null };
	} catch (e) {
		if (e instanceof ApiError) {
			if (e.isUnauthorized) redirect(307, `${base}/login?next=${encodeURIComponent(url.pathname + url.search)}`);
			// Shown in the reader with a way back, rather than the app's error page.
			return { id, book: null, error: { status: e.status, code: e.code, message: e.message } };
		}
		throw e;
	}
};

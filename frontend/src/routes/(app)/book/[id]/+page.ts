import { error } from '@sveltejs/kit';
import { books, browse, koreader, readerReviews, seriesNews, type BookListItem, type Highlight, type ReaderReviews } from '$api';
import { apiLoad } from '$lib/load';
import type { PageLoad } from './$types';

export const load: PageLoad = async ({ fetch, params, parent, depends }) => {
	const id = Number(params.id);
	if (!Number.isInteger(id) || id < 1) error(404, { message: 'Book not found' });
	const [book, { user }] = await Promise.all([apiLoad(() => books.get(id, { fetch })), parent()]);
	depends('app:series-news');
	const signedIn = !user.anonymous;
	// The page works without any of these. They come before it shows, so its tabs don't jump in.
	const [series, news, reviews, highlights] = await Promise.all([
		// The rest of the series, shown as spines.
		book.series
			? browse
					.books('series', book.series.id, { sort: 'seriesasc', per_page: 60 }, { fetch })
					.then((r) => r.items)
					.catch((): BookListItem[] => [])
			: [],
		book.series && user.features?.upcoming ? seriesNews.of(book.series.id, { fetch }).catch(() => null) : null,
		signedIn
			? readerReviews.list(id, { fetch }).catch((): ReaderReviews => ({ ...book.reviews, items: [] }))
			: { ...book.reviews, items: [] },
		signedIn
			? koreader
					.bookHighlights(id, { fetch })
					.then((r) => r.items)
					.catch((): Highlight[] => [])
			: []
	]);
	return { book, series, news, reviews, highlights };
};

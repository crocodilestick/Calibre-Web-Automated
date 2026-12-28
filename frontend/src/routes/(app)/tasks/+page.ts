import { sources, tasks, type BookDownload } from '$api';
import { apiLoad } from '$lib/load';
import { DOWNLOADS_LISTED } from '$lib/downloads';
import type { PageLoad } from './$types';

export const load: PageLoad = async ({ fetch, parent }) => {
	const taskList = apiLoad(() => tasks.list({ fetch }));
	const { user } = await parent();
	// Book requests, when this user may make them (admins see everyone's).
	const admin = user.role.admin;
	const requests: Promise<BookDownload[]> =
		user.features?.book_requests || admin
			? sources
					.downloads({ all: admin, limit: DOWNLOADS_LISTED }, { fetch })
					.then((r) => r.items)
					.catch(() => [])
			: Promise.resolve([]);
	return { items: await taskList, requests: await requests };
};

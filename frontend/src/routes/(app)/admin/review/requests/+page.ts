import { sources, upcoming } from '$api';
import { apiLoad } from '$lib/load';
import type { PageLoad } from './$types';

export const load: PageLoad = async ({ fetch, depends }) => {
	depends('admin:requests');
	const [waiting, handled, settings, books] = await Promise.all([
		apiLoad(() => sources.downloads({ all: true, children: false, waiting: true, limit: 200 }, { fetch })),
		apiLoad(() => sources.downloads({ all: true, waiting: false, limit: 30 }, { fetch })),
		apiLoad(() => sources.settings.get({ fetch })),
		apiLoad(() => upcoming.all({ fetch }))
	]);
	return { waiting, handled: handled.items, approval: settings.approval, upcoming: books.items };
};

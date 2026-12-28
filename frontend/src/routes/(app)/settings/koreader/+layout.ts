import { koreader } from '$api';
import { cwa } from '$lib/api/admin';
import { apiLoad } from '$lib/load';
import type { LayoutLoad } from './$types';

export const load: LayoutLoad = async ({ fetch, parent, depends }) => {
	depends('koreader:setup');
	const { user } = await parent();
	// Admins get these pages as the KOReader tab of Settings, with the server switch.
	const [setup, devices, send, highlights, statistics, settings] = await Promise.all([
		apiLoad(() => koreader.setup({ fetch })),
		apiLoad(() => koreader.devices({ fetch })),
		apiLoad(() => koreader.sendToDevice({ fetch })),
		apiLoad(() => koreader.highlightSync({ fetch })),
		apiLoad(() => koreader.statisticsSync({ fetch })),
		user?.role.admin ? apiLoad(() => cwa.settings.get({ fetch })) : Promise.resolve(null)
	]);
	return { setup, devices, send, highlights, statistics, settings };
};

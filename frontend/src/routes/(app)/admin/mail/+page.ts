import { adminServer, cwa } from '$lib/api/admin';
import { apiLoad } from '$lib/load';
import type { PageLoad } from './$types';

export const load: PageLoad = async ({ fetch }) => {
	const [mail, settings] = await apiLoad(() => Promise.all([adminServer.mail.get({ fetch }), cwa.settings.get({ fetch })]));
	return { mail, settings };
};

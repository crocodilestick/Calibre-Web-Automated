import { admin } from '$lib/api/admin';
import { adminHelpers } from '$lib/api/adminHelpers';
import { apiLoad } from '$lib/load';
import type { PageLoad } from './$types';

export const load: PageLoad = async ({ fetch }) => {
	// Google Drive status is optional: the page still works when it can't be read.
	const [config, gdrive] = await Promise.all([
		apiLoad(() => admin.config.get({ fetch })),
		adminHelpers.gdrive.status({ fetch }).catch(() => null)
	]);
	return { config, gdrive };
};

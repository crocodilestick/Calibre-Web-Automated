import { redirect } from '@sveltejs/kit';
import { base } from '$app/paths';
import { ApiError } from '$api';
import { adminHelpers } from '$lib/api/adminHelpers';
import type { PageLoad } from './$types';

export const load: PageLoad = async ({ fetch }) => {
	try {
		const setup = await adminHelpers.setup.get({ fetch });
		if (setup.configured) redirect(307, `${base}/`);
		const gdrive = setup.google_drive_available ? await adminHelpers.gdrive.status({ fetch }).catch(() => null) : null;
		return { setup, gdrive };
	} catch (e) {
		if (e instanceof ApiError && e.isUnauthorized) redirect(307, `${base}/login?next=${encodeURIComponent(`${base}/setup`)}`);
		// Someone without admin rights: only an administrator can finish this.
		if (e instanceof ApiError && e.status === 403) return { setup: null, gdrive: null };
		throw e;
	}
};

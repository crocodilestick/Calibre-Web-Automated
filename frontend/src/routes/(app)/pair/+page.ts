import { redirect } from '@sveltejs/kit';
import { base } from '$app/paths';
import type { PageLoad } from './$types';

export const load: PageLoad = async ({ parent, url }) => {
	const { user } = await parent();
	// The device gets a sync password for this account, so a real account must approve.
	if (user.anonymous) redirect(307, `${base}/login?next=${encodeURIComponent(url.pathname + url.search)}`);
	return { code: url.searchParams.get('code') ?? '' };
};

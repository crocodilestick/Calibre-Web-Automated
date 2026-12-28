import { redirect } from '@sveltejs/kit';
import { base } from '$app/paths';
import type { PageLoad } from './$types';

export const load: PageLoad = async ({ parent, params, url }) => {
	const { user } = await parent();
	// With anonymous browsing on the app lets Guest in; approving needs a real account.
	if (user.anonymous) redirect(307, `${base}/login?next=${encodeURIComponent(url.pathname)}`);
	return { token: params.token };
};

import { redirect } from '@sveltejs/kit';
import { base } from '$app/paths';
import type { PageLoad } from './$types';

// Magic shelves are listed together with regular shelves, in their own section.
export const load: PageLoad = () => {
	redirect(307, `${base}/shelves#magic`);
};

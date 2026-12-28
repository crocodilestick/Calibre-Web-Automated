import { redirect } from '@sveltejs/kit';
import { base } from '$app/paths';

// The domain lists moved next to the registration switch.
export const load = () => redirect(307, `${base}/admin/sign-in/registration`);

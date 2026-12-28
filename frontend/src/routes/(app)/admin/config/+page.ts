import { redirect } from '@sveltejs/kit';
import { base } from '$app/paths';

// Configuration was split up over the tabs its settings belong to; old links land on Sign-in.
export const load = () => redirect(307, `${base}/admin/sign-in`);

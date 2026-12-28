import { redirect } from '@sveltejs/kit';
import { base } from '$app/paths';

// CWA settings was split over the tabs where each setting belongs; old links land on Import.
export const load = () => redirect(307, `${base}/admin/import`);

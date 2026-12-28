import { admin, cwa } from '$lib/api/admin';
import { apiLoad } from '$lib/load';
import type { PageLoad } from './$types';

export const load: PageLoad = async ({ fetch, depends }) => {
	depends('admin:tasks');
	const [schedule, jobs, convert, fixer] = await apiLoad(() =>
		Promise.all([
			admin.schedule.get({ fetch }),
			cwa.jobs.list({ fetch }),
			cwa.runs.status('convert-library', { fetch }).catch(() => null),
			cwa.runs.status('epub-fixer', { fetch }).catch(() => null)
		])
	);
	return { schedule, jobs, runs: { 'convert-library': convert, 'epub-fixer': fixer } };
};

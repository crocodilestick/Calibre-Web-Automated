import { admin, adminServer } from '$lib/api/admin';
import { apiLoad } from '$lib/load';
import type { PageLoad } from './$types';

export const load: PageLoad = async ({ fetch }) => {
	const [info, config, calibre] = await apiLoad(() =>
		Promise.all([
			adminServer.info({ fetch }),
			admin.config.get({ fetch }).catch(() => null),
			// pip installs only; the Docker image ships calibre and the card stays hidden
			adminServer.calibre.get({ fetch }).catch(() => null)
		])
	);
	return { info, config, ldap: config?.login.type === 'ldap' && config.login.ldap_available, calibre };
};

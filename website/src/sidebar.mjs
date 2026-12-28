// The docs sidebar. English labels live here; translations come from
// src/i18n/sidebar.json (generated from website/i18n/<lang>.po before the build, not committed):
// { "<locale>": { "<English label>": "<translated label>" } }. A missing entry stays English.
import { existsSync, readFileSync } from 'node:fs';

const FILE = new URL('./i18n/sidebar.json', import.meta.url);
const translated = existsSync(FILE) ? JSON.parse(readFileSync(FILE, 'utf8')) : {};

/** Every sidebar label, for the translation template. */
export function sidebarLabels(items = SIDEBAR) {
	return items.flatMap((i) => [i.label, ...(i.items ? sidebarLabels(i.items) : [])]);
}

function withTranslations(item) {
	const translations = {};
	for (const [locale, labels] of Object.entries(translated)) {
		if (labels?.[item.label]) translations[locale] = labels[item.label];
	}
	return {
		...item,
		...(Object.keys(translations).length ? { translations } : {}),
		...(item.items ? { items: item.items.map(withTranslations) } : {}),
	};
}

export const SIDEBAR = [
	{
		label: 'Get started',
		items: [
			{ label: 'What CWA is', slug: 'docs/start/what-is-cwa' },
			{ label: 'Install with Docker', slug: 'docs/start/docker' },
			{ label: 'Install without Docker', slug: 'docs/start/pip' },
			{ label: 'Unraid, Synology and others', slug: 'docs/start/platforms' },
			{ label: 'First run', slug: 'docs/start/first-run' },
			{ label: 'Install on your phone', slug: 'docs/start/install-app' },
			{ label: 'Upgrading from 4.x', slug: 'docs/start/upgrading' },
			{ label: 'Switching to CWA', slug: 'docs/start/switching' },
			{ label: 'Moving from Grimmory or BookOrbit', slug: 'docs/start/moving' },
		],
	},
	{
		label: 'Using CWA',
		items: [
			{ label: 'The library', slug: 'docs/use/library' },
			{ label: 'Search', slug: 'docs/use/search' },
			{ label: 'Adding books', slug: 'docs/use/adding-books' },
			{ label: 'Reviewing new books', slug: 'docs/use/review' },
			{ label: 'Upcoming books', slug: 'docs/use/upcoming' },
			{ label: 'Web stories', slug: 'docs/use/web-stories' },
			{ label: 'Metadata', slug: 'docs/use/metadata' },
			{ label: 'Editing books', slug: 'docs/use/editing' },
			{ label: 'Shelves and magic shelves', slug: 'docs/use/shelves' },
			{ label: 'The web reader', slug: 'docs/use/reader' },
			{ label: 'Ratings and reviews', slug: 'docs/use/ratings' },
			{ label: 'Exporting highlights', slug: 'docs/use/highlights' },
			{ label: 'My reading', slug: 'docs/use/reading' },
			{ label: 'Your year in books', slug: 'docs/use/recap' },
			{ label: 'Your profile', slug: 'docs/use/profile' },
			{ label: 'Duplicates', slug: 'docs/use/duplicates' },
			{ label: 'Tasks', slug: 'docs/use/tasks' },
		],
	},
	{
		label: 'Devices and sync',
		items: [
			{ label: 'Which sync should I use?', slug: 'docs/devices/choose' },
			{ label: 'Kobo', slug: 'docs/devices/kobo' },
			{ label: 'KOReader and Readest', slug: 'docs/devices/koreader' },
			{ label: 'Send to eReader and Kindle', slug: 'docs/devices/send-to-ereader' },
			{ label: 'OPDS catalog', slug: 'docs/devices/opds' },
			{ label: 'Hardcover', slug: 'docs/devices/hardcover' },
		],
	},
	{
		label: 'Users and sign-in',
		items: [
			{ label: 'Users and permissions', slug: 'docs/security/users' },
			{ label: 'Libraries', slug: 'docs/security/libraries' },
			{ label: 'OAuth and OpenID Connect', slug: 'docs/security/oauth' },
			{ label: 'LDAP', slug: 'docs/security/ldap' },
			{ label: 'Reverse proxy sign-in', slug: 'docs/security/reverse-proxy' },
		],
	},
	{
		label: 'Settings',
		collapsed: true,
		items: [
			{ label: 'Overview', slug: 'docs/settings' },
			{ label: 'Sign-in', slug: 'docs/settings/sign-in' },
			{ label: 'Folders and files', slug: 'docs/settings/folders' },
			{ label: 'Import', slug: 'docs/settings/import' },
			{ label: 'Metadata', slug: 'docs/settings/metadata' },
			{ label: 'Integrations', slug: 'docs/settings/integrations' },
			{ label: 'Email server', slug: 'docs/settings/email' },
			{ label: 'View defaults', slug: 'docs/settings/view-defaults' },
			{ label: 'Tasks', slug: 'docs/settings/tasks' },
			{ label: 'Updates', slug: 'docs/settings/updates' },
			{ label: 'Maintenance', slug: 'docs/settings/maintenance' },
			{ label: 'Logs', slug: 'docs/settings/logs' },
			{ label: 'Server', slug: 'docs/settings/server' },
			{ label: 'CWA stats', slug: 'docs/settings/stats' },
			{ label: 'Support', slug: 'docs/settings/support' },
		],
	},
	{
		label: 'Reference',
		items: [
			{ label: 'Environment variables', slug: 'docs/reference/environment' },
			{ label: 'Network shares', slug: 'docs/reference/network-shares' },
			{ label: 'Resetting passwords', slug: 'docs/reference/passwords' },
			{ label: 'HTTPS and reverse proxies', slug: 'docs/running/https' },
			{ label: 'Troubleshooting', slug: 'docs/running/troubleshooting' },
		],
	},
	{
		label: 'Contribute',
		items: [
			{ label: 'Develop and build', slug: 'docs/contribute/develop' },
			{ label: 'How CWA is built', slug: 'docs/contribute/architecture' },
			{ label: 'Translate CWA', slug: 'docs/contribute/translate' },
			{ label: 'Write a metadata provider', slug: 'docs/contribute/providers' },
			{ label: 'Library API for download apps', slug: 'docs/contribute/library-api' },
		],
	},
];

export const sidebar = SIDEBAR.map(withTranslations);

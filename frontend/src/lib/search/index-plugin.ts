/**
 * Vite plugin serving `virtual:search-index`: every app page and setting, read from the
 * route files at build time by extract.ts. Dev reloads it when a page changes.
 */
import { readFileSync, readdirSync, statSync } from 'node:fs';
import { join, relative } from 'node:path';
import type { Plugin } from 'vite';
import { componentImports, extractSettings, pageTitle, routePath, type IndexedPage, type IndexedSetting } from './extract';

const ID = 'virtual:search-index';
const RESOLVED = '\0' + ID;

/** Routes whose controls are settings; the rest are listed as pages only. */
/** Settings pages that search leaves out: they show one account, or work on the accounts ticked in a list. */
export const ACCOUNT_ROUTES = ['/admin/users', '/admin/users/[id]'];

/** Pages under Settings that hold no settings: queues, lists and figures. */
export const OTHER_ROUTES = ['/admin/duplicates', '/admin/review', '/admin/review/duplicates', '/admin/review/hardcover', '/admin/review/kids', '/admin/review/requests', '/admin/stats', '/admin/support'];

export const SETTINGS_ROUTES = [
	'/settings',
	'/settings/koreader',
	'/settings/koreader/manual',
	'/settings/koreader/apps',
	'/settings/koreader/devices',
	'/admin/sign-in',
	'/admin/sign-in/registration',
	'/admin/sign-in/security',
	'/admin/libraries',
	'/admin/libraries/new',
	'/admin/libraries/merge',
	'/admin/libraries/folders',
	'/admin/import',
	'/admin/import/conversion',
	'/admin/import/backups',
	'/admin/metadata',
	'/admin/metadata/repair',
	'/admin/duplicates/settings',
	'/admin/maintenance',
	'/admin/updates',
	'/admin/kobo',
	'/admin/tasks',
	'/admin/logs',
	'/admin/server',
	'/admin/mail',
	'/admin/view',
	'/admin/hardcover',
	'/admin/integrations',
	'/admin/integrations/plugins',
	'/admin/integrations/notifications'
];

function walk(dir: string): string[] {
	return readdirSync(dir).flatMap((name) => {
		const full = join(dir, name);
		return statSync(full).isDirectory() ? walk(full) : [full];
	});
}

/** The settings of one page, with those of the settings components it shows. Adds the files it read to `files`. */
function settingsOn(root: string, file: string, path: string, page: string, files: string[]): IndexedSetting[] {
	const seen = new Set<string>();
	const visit = (src: string): IndexedSetting[] => {
		const out = extractSettings(src, path, page);
		for (const imp of componentImports(src)) {
			if (seen.has(imp)) continue;
			seen.add(imp);
			const compFile = join(root, 'src/lib/components', imp);
			files.push(compFile);
			out.push(...visit(readFileSync(compFile, 'utf8')));
		}
		return out;
	};
	return visit(readFileSync(file, 'utf8'));
}

/** What ACCOUNT_ROUTES hold. Not for search, but the wiki explains these too. */
export function accountSettings(root: string): IndexedSetting[] {
	return ACCOUNT_ROUTES.flatMap((path) => settingsOn(root, join(root, 'src/routes/(app)', path, '+page.svelte'), path, 'Users', []));
}

export function buildIndex(root: string): { pages: IndexedPage[]; settings: IndexedSetting[]; files: string[] } {
	const routes = join(root, 'src/routes/(app)');
	const files: string[] = [];
	const pages: IndexedPage[] = [];
	const settings: IndexedSetting[] = [];

	for (const file of walk(routes).filter((f) => f.endsWith('+page.svelte')).sort()) {
		const path = routePath(relative(root, file));
		if (!path) continue;
		const source = readFileSync(file, 'utf8');
		files.push(file);
		const title = pageTitle(source);
		if (title) pages.push({ path, title });
		if (!SETTINGS_ROUTES.includes(path)) continue;

		settings.push(...settingsOn(root, file, path, title ?? path, files));
	}
	return { pages, settings, files };
}

export function searchIndex(): Plugin {
	let root = process.cwd();
	return {
		name: 'cwa-search-index',
		configResolved(config) {
			root = config.root;
		},
		resolveId(id) {
			return id === ID ? RESOLVED : null;
		},
		load(id) {
			if (id !== RESOLVED) return null;
			const { pages, settings, files } = buildIndex(root);
			for (const f of files) this.addWatchFile(f);
			// The same texts the pages show, so they are translated with the pages' own messages.
			return (
				`import { __t } from '$lib/i18n';\n` +
				`export const pages = ${JSON.stringify(pages)}.map((p) => ({ ...p, title: __t(p.title) }));\n` +
				`const text = (t) => (t ? __t(t) : t);\n` +
				`export const settings = ${JSON.stringify(settings)}.map((s) => ({ ...s, label: text(s.label), description: text(s.description), section: text(s.section), page: text(s.page) }));\n`
			);
		},
		handleHotUpdate({ file, server }) {
			if (!file.endsWith('.svelte')) return;
			const mod = server.moduleGraph.getModuleById(RESOLVED);
			if (mod) server.moduleGraph.invalidateModule(mod);
		}
	};
}

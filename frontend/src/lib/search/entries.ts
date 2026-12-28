/**
 * The local half of the search index: app pages and settings (from the build-time
 * index), filtered by what the signed-in user may open.
 */
import { type MagicShelf, type Shelf, type User } from '$api';
import { BROWSE, LISTS } from '$lib/nav';
import type { IndexedPage, IndexedSetting } from './extract';
import type { Field } from './query';

export type PageEntry = { path: string; title: string; hint: string; keywords?: string };
export type SettingEntry = IndexedSetting & { hash: string };

type Who = (Pick<User, 'role' | 'sidebar' | 'anonymous'> & Partial<Pick<User, 'features'>>) | null;

/** Who may open a route: admins for /admin, signed-in users for their own pages. */
export function canOpen(path: string, user: Who): boolean {
	if (!user) return false;
	const role = user.role;
	if (path === '/search/sources') return !!user.features?.download_sources;
	if (path === '/metadata' && user.features?.whole_library === false) return false;
	if (path === '/admin' || path.startsWith('/admin/')) return role.admin;
	if (path === '/upload') return role.upload;
	if (path === '/table') return role.edit || role.admin;
	if (path === '/magic-shelves/new') return !user.anonymous && (role.edit_shelfs || role.admin);
	if (['/settings', '/tasks', '/shelves'].some((p) => path === p || path.startsWith(`${p}/`))) return !user.anonymous;
	return true;
}

const PAGE_HINTS: Record<string, string> = {
	'/': 'Library',
	'/search': 'Library',
	'/upload': 'Library',
	'/table': 'Library',
	'/shelves': 'Library',
	'/tasks': 'Your account',
	'/settings': 'Your account',
	'/settings/koreader': 'Your account',
	'/settings/koreader/manual': 'Your account',
	'/settings/koreader/apps': 'Your account',
	'/settings/koreader/devices': 'Your account'
};

/** Words people look for that a settings page's title doesn't have. */
const ADMIN_KEYWORDS: Record<string, string> = {
	'/admin/libraries': 'child children kids personal shared private people account switcher loose files',
	'/admin/libraries/new': 'create shared kids children comics rules'
};

/** Every page the user may open: the sidebar's lists plus each titled route. */
export function pageEntries(indexed: IndexedPage[], user: Who): PageEntry[] {
	if (!user) return [];
	const admin = user.role.admin;
	const out: PageEntry[] = [
		{ path: '/search', title: 'Search', hint: 'Library' },
		{ path: '/settings', title: admin ? 'Profile' : 'Your settings', hint: 'Your account', keywords: 'account settings profile password email' }
	];
	for (const b of BROWSE) {
		if (user.sidebar[b.key] ?? true) out.push({ path: `/browse/${b.kind}`, title: b.label, hint: 'Browse' });
	}
	for (const l of LISTS) {
		if ((user.sidebar[l.key] ?? true) && (!user.anonymous || !l.personal))
			out.push({ path: `/lists/${l.kind}`, title: l.label, hint: 'Reading' });
	}
	for (const p of indexed) {
		if (out.some((o) => o.path === p.path)) continue;
		const isAdmin = p.path.startsWith('/admin');
		out.push({
			path: p.path,
			title: p.path === '/admin/tasks' ? 'Scheduled tasks' : p.title,
			hint: isAdmin ? 'Settings' : (PAGE_HINTS[p.path] ?? 'Library'),
			keywords: isAdmin ? `admin administration ${ADMIN_KEYWORDS[p.path] ?? ''}`.trim() : undefined
		});
	}
	if (admin) out.push({ path: '/admin', title: 'Settings', hint: 'Administration', keywords: 'admin administration' });
	return out.filter((p) => canOpen(p.path, user));
}

export function pageFields(p: PageEntry): Field[] {
	return [
		{ text: p.title, weight: 10 },
		{ text: p.hint, weight: 2 },
		{ text: p.keywords ?? '', weight: 2 }
	];
}

/** The link that opens a setting's page scrolled to it (see reveal.ts). */
export function settingHash(label: string): string {
	return `#find=${encodeURIComponent(label)}`;
}

export function settingEntries(indexed: IndexedSetting[], user: Who): SettingEntry[] {
	return indexed.filter((s) => canOpen(s.path, user)).map((s) => ({ ...s, hash: settingHash(s.label) }));
}

export function settingFields(s: SettingEntry): Field[] {
	return [
		{ text: s.label, weight: 10 },
		{ text: s.section, weight: 4 },
		{ text: s.page, weight: 3 },
		{ text: s.description, weight: 1.5 },
		{ text: s.key?.replace(/[._]/g, ' ') ?? '', weight: 1 }
	];
}

export type ShelfEntry = { id: number; name: string; magic: boolean; icon: string | null; count: number | null; is_public: boolean };

export function shelfEntries(shelves: Shelf[], magic: MagicShelf[]): ShelfEntry[] {
	return [
		...shelves.map((s) => ({ id: s.id, name: s.name, magic: false, icon: null, count: s.count, is_public: s.is_public })),
		...magic.map((s) => ({ id: s.id, name: s.name, magic: true, icon: s.icon, count: s.count, is_public: s.is_public }))
	];
}

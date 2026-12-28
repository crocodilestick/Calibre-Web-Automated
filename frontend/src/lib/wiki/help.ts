/** Finding what the wiki says about a setting. Shared by the build (compile.ts) and the app. */

/** One thing the wiki explains: `id` is the section it stands in ('' for the page's top). */
export type HelpEntry = { label: string; text: string; slug: string; id: string; title: string };

/**
 * The wiki page(s) for each settings page, best first. A label is only looked up on these,
 * because names such as "Encryption" appear on several. Longer paths win over shorter ones.
 */
export const PAGES_FOR: Record<string, string[]> = {
	'/settings': ['use/profile', 'devices/hardcover', 'devices/send-to-ereader', 'devices/kobo', 'use/highlights', 'security/oauth'],
	'/settings/koreader': ['devices/koreader'],
	'/admin/users': ['security/users', 'security/libraries', 'use/profile'],
	'/admin/sign-in': ['settings/sign-in', 'security/reverse-proxy', 'security/oauth', 'security/ldap'],
	'/admin/libraries': ['security/libraries'],
	'/admin/libraries/merge': ['use/adding-books'],
	'/admin/libraries/folders': ['settings/folders', 'use/adding-books'],
	'/admin/import': ['settings/import', 'use/review'],
	'/admin/metadata': ['settings/metadata', 'use/metadata'],
	'/admin/review': ['use/review'],
	'/admin/duplicates': ['use/duplicates'],
	'/admin/integrations': ['settings/integrations', 'use/upcoming'],
	'/admin/hardcover': ['devices/hardcover'],
	'/admin/kobo': ['devices/kobo'],
	'/admin/mail': ['settings/email'],
	'/admin/view': ['settings/view-defaults', 'security/users'],
	'/admin/tasks': ['settings/tasks'],
	'/admin/updates': ['settings/updates'],
	'/admin/maintenance': ['settings/maintenance'],
	'/admin/logs': ['settings/logs'],
	'/admin/server': ['settings/server', 'running/https', 'security/ldap'],
	'/admin/stats': ['settings/stats'],
	'/admin/support': ['settings/support']
};

/** A label as the app and the wiki may both write it: no case, step numbers, units or closing dots. */
export function normLabel(label: string): string {
	return label
		.replace(/[’‘]/g, "'")
		.replace(/[“”"]/g, '')
		.replace(/\([^)]*\)/g, ' ')
		.replace(/^\s*(?:step\s+)?\d+\s*[.:]\s*|^\s*step\s+\d+\s*:?\s*/i, '')
		.replace(/\s+/g, ' ')
		.replace(/^\s*:\s*/, '')
		.trim()
		.replace(/[:….]+$/, '')
		.toLowerCase();
}

/** The wiki pages for a route such as '/admin/users/12', from its closest parent. */
export function pagesFor(path: string): string[] {
	const best = Object.keys(PAGES_FOR)
		.filter((p) => path === p || path.startsWith(`${p}/`))
		.sort((a, b) => b.length - a.length)[0];
	return best ? PAGES_FOR[best] : [];
}

/** Looks labels up; entries come sorted best first within a page. */
export class HelpIndex {
	#byLabel = new Map<string, HelpEntry[]>();

	constructor(entries: HelpEntry[]) {
		for (const e of entries) {
			const key = normLabel(e.label);
			const list = this.#byLabel.get(key);
			if (list) list.push(e);
			else this.#byLabel.set(key, [e]);
		}
	}

	find(path: string, label: string): HelpEntry | null {
		const found = this.#byLabel.get(normLabel(label));
		if (!found) return null;
		for (const slug of pagesFor(path)) {
			const hit = found.find((e) => e.slug === slug);
			if (hit) return hit;
		}
		return null;
	}
}

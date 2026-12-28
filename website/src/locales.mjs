// Languages of the docs site. The key is the URL prefix (/de/docs/...) and the folder under
// src/content/docs/ that the translation script writes before the build. A language is only
// switched on when that folder exists, so with no translations the site stays English-only
// (no picker, no redirect).
import { existsSync } from 'node:fs';

export const ALL = {
	root: { label: 'English', lang: 'en' },
	de: { label: 'Deutsch', lang: 'de' },
	fr: { label: 'Français', lang: 'fr' },
	es: { label: 'Español', lang: 'es' },
	it: { label: 'Italiano', lang: 'it' },
	nl: { label: 'Nederlands', lang: 'nl' },
	pl: { label: 'Polski', lang: 'pl' },
	'pt-br': { label: 'Português (Brasil)', lang: 'pt-BR' },
	'zh-cn': { label: '简体中文', lang: 'zh-CN' },
};

export const LOCALES = Object.fromEntries(
	Object.entries(ALL).filter(
		([key]) => key === 'root' || existsSync(new URL(`./content/docs/${key}/`, import.meta.url)),
	),
);

const PREFIXES = Object.keys(LOCALES).filter((k) => k !== 'root');

// Runs in <head> on every docs page. On the first visit to an English page it moves to the
// same page in the browser's language, if the site has it. The picker stores the choice
// (cwa-docs-lang), and a stored choice is never overridden, English included.
export const LANGUAGE_REDIRECT = `(() => {
	const KEY = 'cwa-docs-lang';
	const prefixes = ${JSON.stringify(PREFIXES)};
	const path = location.pathname;
	const current = prefixes.find((p) => path === '/' + p || path.startsWith('/' + p + '/')) || 'root';
	let saved = null;
	try { saved = localStorage.getItem(KEY); } catch {}
	if (saved) return;
	if (current !== 'root') { try { localStorage.setItem(KEY, current); } catch {} return; }
	if (!path.startsWith('/docs/')) return;
	const wanted = (navigator.languages || [navigator.language]).map((l) => String(l).toLowerCase());
	let match = null;
	for (const l of wanted) {
		if (l.startsWith('en')) break;
		const base = l.split('-')[0];
		match = prefixes.find((p) => p === l) ||
			(/^zh-(tw|hk|mo|hant)/.test(l) ? null : prefixes.find((p) => p.split('-')[0] === base));
		if (match) break;
	}
	try { localStorage.setItem(KEY, match || 'root'); } catch {}
	if (match) location.replace('/' + match + path + location.search + location.hash);
})();`;

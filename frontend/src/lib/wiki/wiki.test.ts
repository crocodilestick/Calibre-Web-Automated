import { describe, expect, it } from 'vitest';
import { readFileSync, readdirSync } from 'node:fs';
import { join } from 'node:path';
import { componentImports } from '$lib/search/extract';
import { ACCOUNT_ROUTES, OTHER_ROUTES, SETTINGS_ROUTES, accountSettings, buildIndex } from '$lib/search/index-plugin';
import { APP_TABS, appPath, compilePage, helpEntries, inLanguage, parseNav, sentenceWith, slugOf, snippet } from './compile';
import { HelpIndex, PAGES_FOR, normLabel, pagesFor } from './help';
import { readPo } from '../../../../website/i18n/pages.mjs';
import { buildHelp, buildWiki, languages } from './plugin';
import { searchWiki, wikiDocs, wikiTerms } from './search';

const compile = (md: string, slug = 'settings/import') => compilePage(md, slug, { image: (s) => `/img/${s}` });

const SAMPLE = `---
title: "Import"
description: "What happens: everything."
---

import { Steps } from '@astrojs/starlight/components';

Intro with [Kobo](/docs/devices/kobo/#set-it-up) and **Settings → Kobo → Port for download links**.

## New books

| Setting | What it does |
|---|---|
| Target format | EPUB or KEPUB |
| One, Two | Both of them |

- **Allow uploads:** for people with \`rights\`.
- **Reconnect** reopens the library.

:::caution[Careful]
Do not use <b>this</b> & that.
:::

<Steps>

1. Turn on **Tag uploads**. Then save.

   \`\`\`ini
   import x from 'y';
   \`\`\`

</Steps>
`;

describe('compiling a page', () => {
	const { page, entries } = compile(SAMPLE);
	const all = page.sections.map((s) => s.html).join('');

	it('reads the front matter and cuts at headings', () => {
		expect(page.title).toBe('Import');
		expect(page.description).toBe('What happens: everything.');
		expect(page.sections.map((s) => [s.id, s.level])).toEqual([['', 1], ['new-books', 2]]);
	});
	it('drops MDX but keeps what it wraps, and code as written', () => {
		expect(all).not.toMatch(/Steps|starlight/);
		expect(all).toContain('<ol>');
		expect(all).toContain('import x from');
	});
	it('marks links into the wiki and into the app', () => {
		expect(all).toContain('data-wiki="devices/kobo#set-it-up"');
		expect(all).toContain('data-app="/admin/kobo#find=Port%20for%20download%20links"');
	});
	it('renders asides', () => expect(all).toMatch(/<aside class="wiki-caution"><p class="wiki-aside-title">Careful/));
	it('finds what is said about each label', () => {
		const say = (label: string) => entries.find((e) => e.label === label)?.text;
		expect(say('Target format')).toBe('EPUB or KEPUB');
		expect(say('Two')).toBe('Both of them');
		expect(say('Allow uploads')).toBe('for people with rights.');
		expect(say('Reconnect')).toBe('Reconnect reopens the library.');
		expect(entries.find((e) => e.label === 'Tag uploads')).toMatchObject({ kind: 'mention', text: 'Turn on Tag uploads.' });
	});
});

describe('small parts', () => {
	it('names pages the same from files and links', () => {
		expect(slugOf('settings/index.md')).toBe('settings');
		expect(slugOf('/docs/devices/kobo/#x')).toBe('devices/kobo');
	});
	it('finds app pages', () => {
		expect(appPath('Settings → Import → Conversion → Target format')).toBe('/admin/import/conversion#find=Target%20format');
		expect(appPath('Settings → Integrations → KOReader Sync')).toBe('/admin/integrations#find=KOReader%20Sync');
		expect(appPath('Tools → Profiles')).toBeNull();
	});
	it('compares labels', () => {
		expect(normLabel('Step 4 (optional): Send books')).toBe(normLabel('Send books'));
		expect(normLabel('1. Add a device')).toBe(normLabel('Step 1: Add a device'));
		expect(normLabel('Authors shown before “more” (0 = all)')).toBe('authors shown before more');
	});
	it('picks pages by the closest route', () => {
		expect(pagesFor('/admin/users/12')).toEqual(PAGES_FOR['/admin/users']);
		expect(pagesFor('/settings/koreader')).toEqual(['devices/koreader']);
		expect(pagesFor('/book/1')).toEqual([]);
	});
	it('cuts at sentences', () => {
		expect(sentenceWith('One thing. Two things here. Three.', 'Two things')).toBe('Two things here.');
		expect(snippet(`${'a'.repeat(200)}. ${'b'.repeat(200)}`)).toBe(`${'a'.repeat(200)}.`);
	});
	it('drops passing mentions of things that are not settings', () => {
		const { page, entries } = compile('Press **Save** or **Target format** now.');
		const found = helpEntries(entries, [page], ['Target format']).map((e) => e.label);
		expect(found).toEqual(['Target format']);
	});
	it('reads the sidebar', () => {
		const nav = parseNav("x: { label: 'no' }, sidebar: [{ label: 'Start', items: [{ label: 'A', slug: 'docs/start/a' }] }]");
		expect(nav).toEqual([{ label: 'Start', items: [{ label: 'A', slug: 'start/a' }] }]);
	});
});

describe('the real wiki', () => {
	const root = process.cwd();
	const settingsPages = ['admin', 'settings'].flatMap((top) =>
		readdirSync(join(root, 'src/routes/(app)', top), { recursive: true, encoding: 'utf8' })
			.filter((f) => f.endsWith('+page.svelte'))
			.map((f) => ({ path: `/${top}/${f.replace(/\\/g, '/')}`.replace('/+page.svelte', ''), file: join(root, 'src/routes/(app)', top, f) }))
	);
	/** A page and every settings component it shows. */
	function sourcesOf(file: string, seen = new Set<string>()): string[] {
		if (seen.has(file)) return [];
		seen.add(file);
		componentImports(readFileSync(file, 'utf8')).forEach((c) => sourcesOf(join(root, 'src/lib/components', c), seen));
		return [...seen];
	}
	const markup = (file: string) => readFileSync(file, 'utf8').replace(/<script\b[\s\S]*?<\/script>/g, '');
	const wiki = buildWiki(root);
	const help = new HelpIndex(buildHelp(root, wiki));

	it('has every page in a chapter', () => expect(wiki.pages.filter((p) => p.group === 'More').map((p) => p.slug)).toEqual([]));

	it('has no links that lead nowhere', () => {
		const broken = wiki.pages.flatMap((p) =>
			p.sections.flatMap((s) =>
				[...s.html.matchAll(/data-wiki="([^"]*)"/g)]
					.map((m) => m[1])
					.filter((to) => {
						const [slug, id] = to.split('#');
						const target = wiki.pages.find((x) => x.slug === slug);
						return !target || (id && !target.sections.some((x) => x.id === id));
					})
					.map((to) => `${p.slug} -> ${to}`)
			)
		);
		expect(broken).toEqual([]);
	});

	it('leaves no layout tags behind', () => {
		for (const p of wiki.pages) for (const s of p.sections) expect(s.html, p.slug).not.toMatch(/<\/?[A-Z]\w*[ >]|^:::/m);
	});

	// The wiki explains every setting: add a line to the page in PAGES_FOR when this fails (see README.md).
	it('explains every setting', () => {
		const missing = [...buildIndex(root).settings, ...accountSettings(root)]
			.filter((s) => s.label.length <= 80 && !help.find(s.path, s.label))
			.map((s) => `${s.path}: ${s.label}`);
		expect(missing).toEqual([]);
	});

	// A new page under Settings: add it to SETTINGS_ROUTES, or to one of the lists beside it.
	it('knows every settings page', () => {
		const known = [...SETTINGS_ROUTES, ...ACCOUNT_ROUTES, ...OTHER_ROUTES, '/admin/libraries/[id]'];
		expect(settingsPages.map((p) => p.path).filter((p) => !known.includes(p))).toEqual([]);
	});

	// <Toggle>, <Section> and the Cwa/Config fields draw their own ?. Labels written by hand need a <WikiHelp> right after the text.
	it('has a ? beside every hand-written setting', () => {
		const bare = settingsPages
			.filter((p) => !OTHER_ROUTES.includes(p.path))
			.flatMap((p) => sourcesOf(p.file))
			.flatMap((file) =>
				[...markup(file).matchAll(/<(label|legend)\b([^>]*)>\s*(?:<span\b[^>]*>\s*)*([^<{]*[A-Za-z][^<{]*)(<WikiHelp)?|<p class="text-sm">([^<{]*[A-Za-z][^<{]*)(<WikiHelp)?/g)]
					.filter((m) => !m[4] && !m[6] && !/data-search="skip"|\bsr-only\b/.test(m[2] ?? '') && (m[3] ?? m[5]).trim().length <= 80 && !(m[3] ?? m[5]).trim().endsWith(':'))
					.map((m) => `${file.replace(/^.*\/src\//, '')}: ${(m[3] ?? m[5]).trim()}`)
			);
		expect([...new Set(bare)]).toEqual([]);
	});

	it('knows a page for every Settings tab', () => {
		for (const path of Object.values(APP_TABS)) expect(pagesFor(path), path).not.toEqual([]);
		for (const slug of Object.values(PAGES_FOR).flat()) expect(wiki.pages.some((p) => p.slug === slug), slug).toBe(true);
	});

	describe('search', () => {
		const docs = wikiDocs(wiki.pages);
		const top = (q: string) => searchWiki(docs, q).slice(0, 3).map((h) => h.slug);

		it('answers questions as people type them', () => {
			expect(top('how do I reset my password?')).toContain('reference/passwords');
			expect(top('kobo not syncing')).toContain('devices/kobo');
			expect(top('koreader')).toContain('devices/koreader');
			expect(top('reverse proxy https')).toContain('running/https');
		});
		it('falls back to most of the words', () => expect(top('kobo zzzz covers')).toContain('devices/kobo'));
		it('finds nothing for nonsense', () => expect(searchWiki(docs, 'qwertyuiop')).toEqual([]));
		it('looks at headings only when asked', () => {
			for (const h of searchWiki(docs, 'kobo', { titlesOnly: true })) expect(`${h.title} ${h.page}`).toMatch(/kobo/i);
		});
		it('keeps a question made only of small words', () => expect(wikiTerms('how do i')).not.toEqual([]));
	});
});

describe('a translated wiki', () => {
	const root = process.cwd();
	const english = buildWiki(root);
	const links = (html: string, kind: string) => [...html.matchAll(new RegExp(`data-${kind}="([^"#]*)`, 'g'))].map((m) => m[1]).sort();

	it('keeps section ids, links and the names of settings', () => {
		const md = (s: string) => compilePage(s, 'settings/import', { image: (x) => x, word: (w) => ({ Note: 'Hinweis' })[w] ?? w, english: (w) => ({ Einstellungen: 'Settings', Duplikate: 'Duplicates' })[w] ?? w });
		const en = compile('## New books\n\n- **Allow uploads:** for people.\n\nPress **Tag uploads** here. Then go.\n\n:::note\nSee **Settings → Duplicates**.\n:::');
		const de = inLanguage(en, md('## Neue Bücher\n\n- **Uploads erlauben:** für Leute.\n\nHier **Uploads markieren** drücken. Dann los.\n\n:::note\nSiehe **Einstellungen → Duplikate**.\n:::'))!;
		expect(de.page.sections[0]).toMatchObject({ id: 'new-books', title: 'Neue Bücher' });
		expect(de.page.sections[0].html).toContain('data-app="/admin/duplicates"');
		expect(de.page.sections[0].html).toContain('Hinweis');
		const say = (label: string) => de.entries.find((e) => e.label === label)?.text;
		expect(say('Allow uploads')).toBe('für Leute.');
		expect(say('Tag uploads')).toBe('Hier Uploads markieren drücken.');
	});
	it('stays English where the two pages differ', () => expect(inLanguage(compile('## One'), compile('One'))).toBeNull());

	it.each(languages(root))('fits the English one: %s', (language) => {
		const wiki = buildWiki(root, language);
		wiki.pages.forEach((p, i) => {
			const en = english.pages[i];
			expect(p.slug).toBe(en.slug);
			expect(p.sections.map((s) => s.id)).toEqual(en.sections.map((s) => s.id));
			const [a, b] = [en, p].map((x) => x.sections.map((s) => s.html).join(''));
			expect(links(b, 'wiki'), p.slug).toEqual(links(a, 'wiki'));
			const bold = (html: string) => html.match(/<(strong|em|code|a|img|table|li|aside)\b/g)?.sort();
			expect(bold(b), p.slug).toEqual(bold(a));
		});
		expect(buildHelp(root, wiki).map((e) => `${e.slug} ${e.label}`)).toEqual(buildHelp(root, english).map((e) => `${e.slug} ${e.label}`));
	});
	it('leaves out a translation that adds markup', () => {
		const po = (to: string) => readPo(`msgid "Press **Save**"\nmsgstr ${JSON.stringify(to)}\n`).size;
		expect(po('**Speichern** drücken')).toBe(1);
		for (const bad of ['**Speichern** <img src=x onerror=alert(1)>', '**Speichern** [hier](https://bad.example)', '**Speichern** https://bad.example', '**Speichern** {evil}', 'Speichern']) expect(po(bad), bad).toBe(0);
	});
	it.each([
		['de', 'wie setze ich mein passwort zurück?', 'reference/passwords'],
		['fr', 'comment réinitialiser mon mot de passe ?', 'reference/passwords'],
		['zh_Hans_CN', '如何重置密码？', 'reference/passwords'],
		['es', 'mi kobo no sincroniza', 'devices/kobo']
	])('is searched in its own language: %s', (language, question, slug) => {
		expect(searchWiki(wikiDocs(buildWiki(root, language).pages), question).slice(0, 5).map((h) => h.slug)).toContain(slug);
	});
});

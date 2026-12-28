/** Searching the wiki in the browser: one result per section, with the words around the match. */
import { fold, score, tokens, type Field } from '$lib/search/query';
import type { WikiPage } from './compile';

export type WikiDoc = { slug: string; id: string; title: string; page: string; group: string; text: string };
export type WikiHit = WikiDoc & { excerpt: string };

const ENTITIES: Record<string, string> = { '&lt;': '<', '&gt;': '>', '&quot;': '"', '&#39;': "'", '&amp;': '&' };

/** Every section as plain text. Built once, when search first needs it. */
export function wikiDocs(pages: WikiPage[]): WikiDoc[] {
	return pages.flatMap((p) =>
		p.sections.map((s) => ({
			slug: p.slug,
			id: s.level === 1 ? '' : s.id,
			title: s.title,
			page: p.title,
			group: p.group,
			text: (s.level === 1 ? `${p.description} ` : '') + plain(s.html)
		}))
	);
}

function plain(html: string): string {
	return html
		.replace(/<pre[\s\S]*?<\/pre>/g, (m) => m.replace(/\n/g, ' '))
		.replace(/<\/(p|li|td|th|h\d|div)>/g, ' ')
		.replace(/<[^>]+>/g, '')
		.replace(/&(lt|gt|quot|#39|amp);/g, (m) => ENTITIES[m])
		.replace(/\s+/g, ' ')
		.trim();
}

/** Words people wrap a question in. "how do I reset my password" looks for reset and password. */
const ASKING = new Set(
	[
		"how do does did i can cant can't what why where when which who not isnt isn't doesnt doesn't dont don't wont won't with from are me should would use work working get set up if this that there",
		'wie was warum wo wann wer welche welcher welches ich mein meine meinen meiner kann muss mit von nicht ist sind der die das den dem ein eine einen und zu auf im',
		'comment quoi que quel quelle quels quelles pourquoi ou quand qui je mon ma mes peux puis avec de du des le la les un une ne pas est sont et sur faire',
		'como que cual cuales por donde cuando quien mi mis puedo con del el los las una no es son en hacer',
		'come cosa perche dove quando chi quale quali io mio mia miei posso con di del della il lo gli non e sono per fare',
		'hoe wat waarom waar wanneer wie welke ik mijn kan met van niet is zijn de het een op doen',
		'jak co dlaczego gdzie kiedy kto ktory ktora ktore moj moja moje moge z ze nie jest sa na do w',
		'qual quais onde quem eu meu minha meus minhas posso com da do os as um uma nao fazer',
		'如何 怎么 怎样 什么 为什么 哪里 哪个 我 我的 的 可以 能 不能 吗 是 在 了'
	]
		.join(' ')
		.split(' ')
);

/** "syncing" and "synced" also find "sync". */
const stem = (w: string) => (w.length > 5 ? w.replace(/(?:ing|ed)$/, '') : w);

/** Chinese is written without spaces: cut it into words. */
const apart = (w: string): string[] =>
	/\p{Script=Han}/u.test(w) ? [...new Intl.Segmenter('zh', { granularity: 'word' }).segment(w)].filter((x) => x.isWordLike).map((x) => x.segment) : [w];

export function wikiTerms(term: string): string[] {
	const words = tokens(term.replace(/[?!.]+(?=\s|$)|[？！。]/g, '')).flatMap(apart);
	const telling = words.filter((w) => !ASKING.has(w));
	return [...new Set((telling.length ? telling : words).map(stem))];
}

const fields = (d: WikiDoc): Field[] => [
	{ text: d.title, weight: 10 },
	{ text: d.page, weight: 5 },
	{ text: d.text, weight: 1.5 },
	{ text: d.group, weight: 1 }
];

/**
 * Sections matching `term`, best first. When none has every word, those with most of
 * them. `titlesOnly` looks at headings alone, for the search across everything.
 */
export function searchWiki(docs: WikiDoc[], term: string, { limit = 40, titlesOnly = false } = {}): WikiHit[] {
	const words = wikiTerms(term);
	if (!words.length) return [];
	const look = (d: WikiDoc) => (titlesOnly ? fields(d).slice(0, 2) : fields(d));
	const ranked = (want: (d: WikiDoc) => number) =>
		docs
			.map((d, i) => ({ d, i, s: want(d) }))
			.filter((r) => r.s > 0)
			.sort((a, b) => b.s - a.s || a.i - b.i)
			.slice(0, limit)
			.map(({ d }) => ({ ...d, excerpt: excerpt(d.text, words) }));
	const all = ranked((d) => score(words.join(' '), look(d)));
	if (all.length || titlesOnly || words.length < 2) return all;
	const enough = Math.ceil(words.length / 2);
	return ranked((d) => {
		const hits = words.map((w) => score(w, look(d))).filter((s) => s > 0);
		return hits.length >= enough ? hits.length * 100 + hits.reduce((a, b) => a + b, 0) : 0;
	});
}

/** The part of `text` where most of `words` stand together, starting at a word. */
export function excerpt(text: string, words: string[], size = 150): string {
	const folded = fold(text);
	let at = -1;
	let most = 0;
	for (const word of words) {
		for (let i = folded.indexOf(word); i !== -1; i = folded.indexOf(word, i + word.length)) {
			const near = folded.slice(i, i + size - 40);
			const count = words.filter((w) => near.includes(w)).length;
			if (count > most || (count === most && i < at)) [at, most] = [i, count];
		}
	}
	if (at < size * 0.6) return text.slice(0, size * 2);
	const from = text.lastIndexOf(' ', at - 40) + 1;
	return '…' + text.slice(from, from + size * 2);
}

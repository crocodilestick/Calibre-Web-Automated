// @ts-check
/**
 * The wiki's Markdown as texts to translate, and back. A text is a paragraph, a heading, a list
 * item, a table cell, a callout's title or a page's title and description. Code blocks, tags and
 * addresses stay out of it. A text without a translation stays English, so an edited paragraph
 * reads in English until its translation is updated, never outdated.
 *
 * Used by the website (build.mjs) and by the app's own copy (frontend/src/lib/wiki/plugin.ts).
 * Translations are in <language>.po beside this file; scripts/update_wiki_translations.py keeps
 * them in step with the pages.
 */

const LETTERS = /\p{L}{2,}/u;
/** What stands before a text on its line: indent, quote, list mark, number, checkbox, heading. */
const LEAD = /^(\s*(?:>\s*)*(?:(?:[-*+]|\d+[.)])\s+(?:\[[ xX]\]\s+)?)?(?:#{1,6}\s+)?)(.*?)(\s*)$/;

/** Code, links and markup taken out, is anything left to translate? @param {string} text */
function translatable(text) {
	const words = text
		.replace(/`[^`]*`/g, ' ')
		.replace(/\]\([^)]*\)/g, ' ')
		.replace(/<[^>]*>/g, ' ')
		.replace(/https?:\S+/g, ' ');
	return LETTERS.test(words);
}

/** Splits a table row on its | marks, leaving \| and `a|b` alone. @param {string} row */
function cells(row) {
	const out = [''];
	let code = false;
	for (let i = 0; i < row.length; i++) {
		const c = row[i];
		if (c === '\\' && i + 1 < row.length) out[out.length - 1] += c + row[++i];
		else if (c === '|' && !code) out.push('');
		else {
			if (c === '`') code = !code;
			out[out.length - 1] += c;
		}
	}
	return out;
}

const unquote = (/** @type {string} */ v) => (/^".*"$/.test(v) ? JSON.parse(v) : v.replace(/^'(.*)'$/, '$1').replaceAll("''", "'"));

/**
 * The page with every text replaced by `each(text)`.
 * @param {string} source
 * @param {(text: string) => string} each
 */
export function mapTexts(source, each) {
	const swap = (/** @type {string} */ text) => (translatable(text) ? each(text) : text);
	const lines = source.split('\n');
	const out = [];
	let i = 0;
	if (lines[0] === '---') {
		out.push(lines[i++]);
		for (; i < lines.length && lines[i] !== '---'; i++) {
			const field = lines[i].match(/^(title|description):\s*(.+?)\s*$/);
			out.push(field ? `${field[1]}: ${JSON.stringify(swap(unquote(field[2])))}` : lines[i]);
		}
		out.push(lines[i++]);
	}
	let fence = '';
	for (; i < lines.length; i++) {
		const line = lines[i];
		const mark = line.match(/^\s*(`{3,}|~{3,})/)?.[1];
		if (fence) {
			if (mark && mark.startsWith(fence) && line.trim() === mark) fence = '';
			out.push(line);
			continue;
		}
		if (mark) {
			fence = mark;
			out.push(line);
			continue;
		}
		const callout = line.match(/^(\s*:::\w+\[)(.*)(\].*)$/);
		if (callout) {
			out.push(callout[1] + swap(callout[2]) + callout[3]);
			continue;
		}
		if (/^\s*(:::|import\s|export\s|$)/.test(line) || /^[\s|:-]+$/.test(line)) {
			out.push(line);
			continue;
		}
		if (/^\s*\|/.test(line)) {
			out.push(cells(line).map((c) => c.replace(/^(\s*)(.*?)(\s*)$/s, (_, a, text, b) => a + swap(text).replace(/(?<!\\)\|/g, '\\|') + b)).join('|'));
			continue;
		}
		if (/^\s*<\/?[A-Za-z][^>]*>\s*$/.test(line)) {
			// A tag on its own line: only what it shows is text.
			out.push(line.replace(/\b(title|label|alt)="([^"]*)"/g, (_, name, text) => `${name}="${swap(text).replaceAll('"', '&quot;')}"`));
			continue;
		}
		const [, lead, first, trail] = /** @type {RegExpMatchArray} */ (line.match(LEAD));
		// A paragraph written over several lines is one text.
		let text = first;
		let end = trail;
		while (!lead.includes('#') && i + 1 < lines.length && goesOn(lines[i + 1])) {
			const next = lines[++i].match(/^\s*(.*?)(\s*)$/);
			text += ` ${next?.[1]}`;
			end = next?.[2] ?? '';
		}
		out.push(lead + swap(text) + end);
	}
	return out.join('\n');
}

/** Whether a line continues the paragraph above it. */
const goesOn = (/** @type {string} */ line) =>
	line.trim() !== '' && !/^\s*(:::|\||>|#{1,6}\s|[-*+]\s|\d+[.)]\s|`{3}|~{3}|<\/?[A-Z]|import\s)/.test(line);

/** @param {string} source */
export function texts(source) {
	/** @type {string[]} */
	const found = [];
	mapTexts(source, (t) => (found.push(t), t));
	return found;
}

/** The headings of a page, as written. @param {string} source */
export function headings(source) {
	const out = [];
	let fence = false;
	for (const line of source.split('\n')) {
		if (/^\s*(`{3}|~{3})/.test(line)) fence = !fence;
		else if (!fence) {
			const m = line.match(/^#{1,6}\s+(.*?)\s*$/);
			if (m) out.push(m[1]);
		}
	}
	return out;
}

/** What a translation must leave as it is: code, links, tags and braces, bold marks. */
function fixed(/** @type {string} */ text) {
	const bare = text.replace(/`[^`]*`/g, '');
	return JSON.stringify([
		(text.match(/`[^`]*`/g) ?? []).sort(),
		(bare.match(/\]\([^)]*\)|\]\[[^\]]*\]|\bhttps?:[^\s)\]>]*|\bwww\.[^\s)\]>]*/g) ?? []).sort(),
		(bare.match(/<[^>]*>?|\{[^}]*\}?/g) ?? []).sort(),
		bare.split('**').length
	]);
}

/**
 * Whether `to` may stand in for `id` on a page. Translations come from anybody on Weblate and end
 * up as HTML, so one that adds or changes a tag, a link or code is left out.
 * @param {string} id @param {string} to
 */
export const keeps = (id, to) => fixed(id) === fixed(to) && !/\n/.test(to);

/**
 * Chinese writes bold text without spaces around it (**主题：**选择). Markdown doesn't see the bold
 * when punctuation or a link on its edge touches a letter or code outside: a space there helps.
 * @param {string} to
 */
const spaced = (to) =>
	to.replace(/([\p{L}\p{N}`)])?\*\*([^*]+)\*\*(?=([\p{L}\p{N}`[])?)/gu, (_, before = '', bold, after) => {
		const open = before && /^[\p{P}\p{S}]/u.test(bold) ? ' ' : '';
		const close = after && /[\p{P}\p{S}]$/u.test(bold) ? ' ' : '';
		return `${before}${open}**${bold}**${close}`;
	});

/** A .po file's translations, English to translation; without fuzzy and unsafe ones. @param {string} po */
export function readPo(po) {
	/** @type {Map<string, string>} */
	const found = new Map();
	for (const block of po.split(/\r?\n\s*\r?\n/)) {
		if (/^#,.*\bfuzzy\b/m.test(block)) continue;
		const text = (/** @type {string} */ name) => {
			const m = block.match(new RegExp(`^${name} ((?:".*"\\s*)+)`, 'm'));
			return m ? [...m[1].matchAll(/^"(.*)"\s*$/gm)].map((x) => JSON.parse(`"${x[1]}"`)).join('') : '';
		};
		const id = text('msgid');
		const to = text('msgstr');
		if (id && to && keeps(id, to)) found.set(id, spaced(to));
	}
	return found;
}

/** Words the wiki shows that are on none of its pages. */
export const WORDS = ['Note', 'Tip', 'Caution', 'Danger'];

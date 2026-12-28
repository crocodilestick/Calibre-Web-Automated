/**
 * Translated texts. The server puts the reader's language on window.__cwa_i18n before any
 * of the app's code runs (cps/spa.py, /i18n.js), so a text can be looked up anywhere,
 * constants included. Changing the language reloads the page.
 *
 * One English word can need two translations: 'Read##the button that opens the book' shows as
 * Read, and translators see what is meant.
 *
 * Nobody writes __t() by hand: frontend/i18n/transform.mjs adds the calls at build time,
 * and scripts/update_webapp_translations.py collects the same texts for translators.
 */
interface Catalog {
	locale: string;
	/** The plural form for n = 0..199, one digit each. */
	plurals: string;
	messages: Record<string, string | string[]>;
}

const NONE: Catalog = { locale: 'en', plurals: '', messages: {} };
const catalog: Catalog = (typeof window !== 'undefined' && (window as { __cwa_i18n?: Catalog }).__cwa_i18n) || NONE;
const has = (id: string) => Object.hasOwn(catalog.messages, id);

/** The language the page was loaded in. */
export const locale = catalog.locale;

/**
 * How dates and numbers are written: in the app's language, with the habits of the region the
 * browser is set to (English on a German computer: 24/12/2026, 21:00).
 */
export function formatLocale(language: string, browser: readonly string[]): string {
	const app = language.replaceAll('_', '-');
	const base = app.split('-')[0];
	try {
		const same = browser.find((l) => l.split('-')[0] === base);
		if (same && !app.includes('-')) return Intl.getCanonicalLocales(same)[0];
		const region = browser[0] && new Intl.Locale(browser[0]).maximize().region;
		const tag = app.includes('-') || !region ? app : `${base}-${region}`;
		return Intl.getCanonicalLocales(tag)[0];
	} catch {
		return base;
	}
}

export const dateLocale =
	typeof window === 'undefined' ? undefined : formatLocale(locale, navigator.languages ?? [navigator.language]);

// date.toLocaleDateString() and friends follow the browser when no language is named. Here they
// follow the app, so no caller has to remember it.
if (dateLocale) {
	for (const [proto, name] of [
		[Date.prototype, 'toLocaleString'],
		[Date.prototype, 'toLocaleDateString'],
		[Date.prototype, 'toLocaleTimeString'],
		[Number.prototype, 'toLocaleString']
	] as unknown as [Record<string, unknown>, string][]) {
		const original = proto[name] as (locales?: Intl.LocalesArgument, options?: object) => string;
		proto[name] = function (this: unknown, locales?: Intl.LocalesArgument, options?: object) {
			const named = Array.isArray(locales) ? locales.length > 0 : locales !== undefined;
			return original.call(this as Date, named ? locales : dateLocale, options);
		};
	}
}

/** Where people correct and add translations. */
export const WEBLATE = 'https://hosted.weblate.org/projects/calibre-web-automated/';

/** A language in its own words: "Deutsch" for de, "português (Brasil)" for pt_BR. */
export function languageName(code: string): string {
	const tag = code.replaceAll('_', '-');
	try {
		return new Intl.DisplayNames([tag], { type: 'language' }).of(tag) ?? code;
	} catch {
		return code;
	}
}

function fill(text: string, args: unknown[]): string {
	return args.length ? text.replace(/\{(\d+)\}/g, (all, i) => (i in args ? String(args[i] ?? '') : all)) : text;
}

/** The text in the reader's language, or as it is; {0}, {1}... are replaced by args. */
export function __t(id: string, ...args: unknown[]): string {
	const found = has(id) ? catalog.messages[id] : id.replace(/##.*$/s, '');
	return fill(typeof found === 'string' ? found : found[0], args);
}

/** A label inside a sentence: "Filter authors". German nouns keep their capital. */
export const inSentence = (label: string): string => (locale.startsWith('de') ? label : label.toLowerCase());

/** The English texts a text on the page may stand for: several can share a translation. */
export function originals(shown: string): string[] {
	return Object.keys(catalog.messages).filter((id) => catalog.messages[id] === shown);
}

/** Like __t for a text that depends on a number. */
export function __n(one: string, many: string, n: number, ...args: unknown[]): string {
	return fill(pluralText(one, many, n), args);
}

export function pluralText(one: string, many: string, n: number): string {
	const forms = has(one) ? catalog.messages[one] : null;
	if (!Array.isArray(forms) || !catalog.plurals) return n === 1 ? one : many;
	const at = Math.abs(Math.trunc(n));
	const form = Number(catalog.plurals[at < 200 ? at : 100 + (at % 100)]);
	return forms[form] ?? forms[forms.length - 1];
}

/** "1 book", "12 books": plural(12, 'book'). Name the plural when it isn't just an added s. */
export function plural(n: number, one: string, many = `${one}s`): string {
	return __n(`{0} ${one}`, `{0} ${many}`, n, n.toLocaleString());
}

/** A text the server sends in English ("Book not found"), when a translation is known. */
export const translateServer = (text: string): string => __t(text);

export type Part = string | { i: number; parts: Part[] };

/** "Read <0>the guide</0> {1}" as text and numbered elements, for T.svelte. */
export function parts(text: string, args: unknown[]): Part[] {
	const top: Part[] = [];
	const open: { i: number; parts: Part[] }[] = [];
	const here = () => open.at(-1)?.parts ?? top;
	let at = 0;
	for (const m of text.matchAll(/<(\/?)(\d+)(\/?)>/g)) {
		if (m.index > at) here().push(fill(text.slice(at, m.index), args));
		at = m.index + m[0].length;
		if (m[1]) {
			// A translation that closes the wrong element still shows all its text.
			if (open.at(-1)?.i === Number(m[2])) open.pop();
		} else {
			const el = { i: Number(m[2]), parts: [] };
			here().push(el);
			if (!m[3]) open.push(el);
		}
	}
	if (at < text.length) here().push(fill(text.slice(at), args));
	return top;
}

/** Loads the page again when the signed-in user reads another language than the page was
 * loaded in: right after signing in, or after changing it on Profile. Once per language,
 * so a cached i18n.js can't cause a loop. */
export function reloadForLocale(wanted: string) {
	if (catalog === NONE || !wanted) return;
	try {
		if (wanted === locale) return sessionStorage.removeItem('cwa-locale');
		if (sessionStorage.getItem('cwa-locale') === wanted) return;
		sessionStorage.setItem('cwa-locale', wanted);
	} catch {
		return;
	}
	window.location.reload();
}

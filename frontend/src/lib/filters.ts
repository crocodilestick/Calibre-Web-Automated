/**
 * The Filter button's choices. The address holds them (?tag=Fantasy&stars=4), so a filtered list
 * can be shared and Back works; the server gets them as magic shelf rules, so a shelf saved from
 * a filter finds the same books. cps/old_links.py writes these addresses too.
 */
import type { BrowseKind, MagicShelfRule, MagicShelfRuleGroup, Shelf } from '$api';
import { dateLocale, locale } from '$lib/i18n';
import { newRule, registerCustomFields, type RuleColumn } from '$lib/components/shelves/rules';

/** From and to, both included; '' is open. */
export type Range = [string, string];

export interface Filters {
	read: '' | 'unread' | 'reading' | 'read';
	/** At least this many stars, in halves; 0 is any. */
	stars: number;
	unrated: boolean;
	tag: string[];
	/** Books need every chosen tag, not one of them. */
	allTags: boolean;
	notag: string[];
	lang: string[];
	format: string[];
	author: string[];
	series: string[];
	publisher: string[];
	/** A shelf's id. */
	shelf: string;
	/** Words in the description. */
	about: string;
	pages: Range;
	year: Range;
	/** Added within this many days. */
	added: string;
	files: '' | 'none' | 'some';
	/** Custom columns: cc_<id> and what was chosen, a from and a to for numbers and dates. */
	columns: Record<string, string[]>;
}

/** The fields that hold a list of names. */
export const LISTS = ['tag', 'notag', 'lang', 'format', 'author', 'series', 'publisher'] as const;
const RANGED = ['int', 'float', 'datetime'];

export const isRanged = (column: RuleColumn) => RANGED.includes(column.datatype);

function oneOf<T extends string>(value: string | null, allowed: readonly T[]): T | '' {
	return (allowed as readonly string[]).includes(value ?? '') ? (value as T) : '';
}

/** "300..", "..1950" or "300..500"; anything that isn't the pattern is dropped. */
function range(value: string | null, pattern: RegExp): Range {
	const [from = '', to = ''] = (value ?? '').split('..');
	return [pattern.test(from) ? from : '', pattern.test(to) ? to : ''];
}

export function readFilters(params: URLSearchParams): Filters {
	const list = (name: string) => [...new Set(params.getAll(name).filter(Boolean))];
	const stars = Number(params.get('stars'));
	const unrated = params.get('rated') === 'no';
	const columns: Record<string, string[]> = {};
	for (const name of new Set(params.keys())) if (/^cc_\d+$/.test(name) && list(name).length) columns[name] = list(name);
	return {
		read: oneOf(params.get('read'), ['unread', 'reading', 'read']),
		stars: !unrated && Number.isInteger(stars * 2) && stars > 0 && stars <= 5 ? stars : 0,
		unrated,
		tag: list('tag'),
		allTags: params.get('tags') === 'all',
		notag: list('notag'),
		lang: list('lang'),
		format: list('format'),
		author: list('author'),
		series: list('series'),
		publisher: list('publisher'),
		shelf: /^\d+$/.test(params.get('shelf') ?? '') ? params.get('shelf')! : '',
		about: (params.get('about') ?? '').trim(),
		pages: range(params.get('pages'), /^\d{1,6}$/),
		year: range(params.get('year'), /^\d{1,4}$/),
		added: oneOf(params.get('added'), ['7', '30', '365']),
		files: oneOf(params.get('files'), ['none', 'some']),
		columns
	};
}

export const NO_FILTERS = readFilters(new URLSearchParams());

/** The address with these filters, back on page 1; its search words and sort stay. */
export function withFilters(url: URL, f: Filters): string {
	const next = new URL(url);
	const p = next.searchParams;
	const own = ['page', 'read', 'stars', 'rated', 'tags', 'shelf', 'about', 'pages', 'year', 'added', 'files', ...LISTS];
	for (const name of [...own, ...[...p.keys()].filter((k) => k.startsWith('cc_'))]) p.delete(name);
	const put = (name: string, value: string) => value && p.set(name, value);
	const span = ([from, to]: Range) => (from || to ? `${from}..${to}` : '');
	put('read', f.read);
	put('stars', f.stars ? String(f.stars) : '');
	put('rated', f.unrated ? 'no' : '');
	for (const name of LISTS) for (const value of f[name]) p.append(name, value);
	put('tags', f.allTags ? 'all' : '');
	put('shelf', f.shelf);
	put('about', f.about.trim());
	put('pages', span(f.pages));
	put('year', span(f.year));
	put('added', f.added);
	put('files', f.files);
	for (const [name, values] of Object.entries(f.columns)) for (const value of values) if (value && value !== '..') p.append(name, value);
	return `${next.pathname}${next.search}`;
}

const READ = { unread: 0, reading: 2, read: 1 };

/** A day before or after a date, for rules that leave their own date out. */
function dayFrom(date: string, days: number): string {
	const day = new Date(`${date}T00:00:00Z`);
	day.setUTCDate(day.getUTCDate() + days);
	return day.toISOString().slice(0, 10);
}

function columnRules(column: RuleColumn, values: string[], rule: Rule): MagicShelfRule[] {
	const id = `cc_${column.id}`;
	const [value] = values;
	switch (column.datatype) {
		case 'bool':
			return [rule(id, 'equal', value === '1' ? 1 : 0)];
		case 'rating':
			return [rule(id, 'greater_or_equal', Number(value) * 2)];
		case 'comments':
			return [rule(id, 'contains', value)];
		case 'int':
		case 'float': {
			const [from, to] = range(value, /^-?\d+(\.\d+)?$/);
			return [...(from ? [rule(id, 'greater_or_equal', Number(from))] : []), ...(to ? [rule(id, 'less_or_equal', Number(to))] : [])];
		}
		case 'datetime': {
			const [from, to] = range(value, /^\d{4}-\d\d-\d\d$/);
			return [...(from ? [rule(id, 'newer_than', dayFrom(from, -1))] : []), ...(to ? [rule(id, 'older_than', dayFrom(to, 1))] : [])];
		}
		default:
			return [rule(id, 'in', values)];
	}
}

type Rule = (field: string, operator: string, value: MagicShelfRule['value']) => MagicShelfRule;

/** The filters as magic shelf rules, or null without any. */
export function toRules(f: Filters, columns: RuleColumn[] | null | undefined): MagicShelfRuleGroup | null {
	registerCustomFields(columns); // newRule() has to know them
	const rule: Rule = (field, operator, value) => ({ ...newRule(field), operator, value });
	const rules: MagicShelfRule[] = [];
	if (f.read) rules.push(rule('read_status', 'equal', READ[f.read]));
	if (f.stars) rules.push(rule('rating', 'greater_or_equal', f.stars * 2));
	if (f.unrated) rules.push(rule('rating', 'is_empty', null));
	if (f.allTags) rules.push(...f.tag.map((t) => rule('tag', 'equal', t)));
	else if (f.tag.length) rules.push(rule('tag', 'in', f.tag));
	if (f.notag.length) rules.push(rule('tag', 'not_in', f.notag));
	if (f.lang.length) rules.push(rule('language', 'in', f.lang));
	if (f.format.length) rules.push(rule('format', 'in', f.format));
	for (const name of ['author', 'series', 'publisher'] as const) if (f[name].length) rules.push(rule(name, 'in', f[name]));
	if (f.shelf) rules.push(rule('shelf', 'equal', Number(f.shelf)));
	if (f.about) rules.push(rule('comments', 'contains', f.about));
	if (f.pages[0]) rules.push(rule('pages', 'greater_or_equal', Number(f.pages[0])));
	if (f.pages[1]) rules.push(rule('pages', 'less_or_equal', Number(f.pages[1])));
	const year = (y: number, end: string) => `${String(y).padStart(4, '0')}-${end}`;
	const [since, until] = f.year.map(Number);
	if (since) rules.push(rule('pubdate', 'newer_than', year(since - 1, '12-31')));
	// Calibre writes 1 January 101 for a book without a date, which is not an old book.
	else if (until) rules.push(rule('pubdate', 'newer_than', '0101-01-02'));
	if (until) rules.push(rule('pubdate', 'older_than', year(until + 1, '01-01')));
	if (f.added) rules.push(rule('timestamp', 'newer_than', f.added));
	if (f.files) rules.push(rule('format', f.files === 'none' ? 'is_empty' : 'is_not_empty', null));
	for (const c of columns ?? []) if (f.columns[`cc_${c.id}`]) rules.push(...columnRules(c, f.columns[`cc_${c.id}`], rule));
	return rules.length ? { condition: 'AND', rules } : null;
}

/** What the server takes as ?filter=. */
export function filterParam(f: Filters, columns: RuleColumn[] | null | undefined): string | undefined {
	const rules = toRules(f, columns);
	return rules ? JSON.stringify(rules) : undefined;
}

/** For a page's load: the filters in its address, and ?filter= for the server. */
export async function loadFilters(url: URL, parent: () => Promise<{ user?: { custom_columns?: RuleColumn[] } | null }>) {
	const filters = readFilters(url.searchParams);
	// Only a custom column needs the account's list of them.
	const columns = Object.keys(filters.columns).length ? (await parent()).user?.custom_columns : [];
	return { filters, filter: filterParam(filters, columns) };
}

const BROWSE_FIELDS: Partial<Record<BrowseKind, string>> = {
	authors: 'author',
	series: 'series',
	tags: 'tag',
	publishers: 'publisher',
	languages: 'language',
	formats: 'format'
};

/** The rule that stands for a browse page ("Tag is Fantasy"), or null where there is none. */
export function browseRule(kind: BrowseKind, id: string, name: string): MagicShelfRule | null {
	const field = BROWSE_FIELDS[kind];
	if (!field || id === '-1' || id === 'none') return null;
	return { ...newRule(field), operator: 'equal', value: field === 'language' ? id : name };
}

export function languageLabel(code: string): string {
	try {
		return new Intl.DisplayNames([locale.replaceAll('_', '-')], { type: 'language' }).of(code) ?? code;
	} catch {
		return code;
	}
}

/** "3.5★ and up" */
export const atLeast = (stars: number) => (stars === 5 ? '5★' : `${stars.toLocaleString(dateLocale)}★ and up`);

export interface Chip {
	key: string;
	text: string;
	negated?: boolean;
	/** The filters without this one. */
	without: Filters;
}

/** One chip for each active filter. */
export function filterChips(f: Filters, columns: RuleColumn[] | null | undefined, shelves: Pick<Shelf, 'id' | 'name'>[]): Chip[] {
	const chips: Chip[] = [];
	const chip = (key: string, text: string, change: Partial<Filters>, negated = false) =>
		chips.push({ key, text, negated, without: { ...f, ...change } });
	const minus = (name: (typeof LISTS)[number], value: string) => ({ [name]: f[name].filter((v) => v !== value) });

	if (f.read === 'unread') chip('read', 'Unread', { read: '' });
	if (f.read === 'reading') chip('read', 'Reading', { read: '' });
	if (f.read === 'read') chip('read', 'Read##read status', { read: '' });
	if (f.stars) chip('stars', atLeast(f.stars), { stars: 0 });
	if (f.unrated) chip('stars', 'Not rated', { unrated: false });
	for (const v of f.tag) chip(`tag:${v}`, String(v), minus('tag', v));
	for (const v of f.notag) chip(`notag:${v}`, String(v), minus('notag', v), true);
	for (const v of f.lang) chip(`lang:${v}`, languageLabel(v), minus('lang', v));
	for (const name of ['format', 'author', 'series', 'publisher'] as const)
		for (const v of f[name]) chip(`${name}:${v}`, String(v), minus(name, v));
	if (f.shelf) {
		const shelf = shelves.find((s) => String(s.id) === f.shelf)?.name;
		chip('shelf', shelf ? `On ${shelf}` : 'On a shelf that is gone', { shelf: '' });
	}
	if (f.about) chip('about', `Description: ${f.about}`, { about: '' });
	const [least, most] = f.pages;
	if (least && most) chip('pages', `${least} to ${most} pages`, { pages: ['', ''] });
	else if (least) chip('pages', `${least} pages or more`, { pages: ['', ''] });
	else if (most) chip('pages', `${most} pages or fewer`, { pages: ['', ''] });
	const [since, until] = f.year;
	if (since && until) chip('year', since === until ? `Published in ${since}` : `Published ${since} to ${until}`, { year: ['', ''] });
	else if (since) chip('year', `Published since ${since}`, { year: ['', ''] });
	else if (until) chip('year', `Published up to ${until}`, { year: ['', ''] });
	if (f.added === '7') chip('added', 'Added in the last 7 days', { added: '' });
	if (f.added === '30') chip('added', 'Added in the last 30 days', { added: '' });
	if (f.added === '365') chip('added', 'Added in the last year', { added: '' });
	if (f.files === 'none') chip('files', 'Without files', { files: '' });
	if (f.files === 'some') chip('files', 'With files', { files: '' });
	for (const c of columns ?? []) {
		const name = `cc_${c.id}`;
		const values = f.columns[name];
		if (!values) continue;
		const { [name]: _gone, ...others } = f.columns;
		if (c.datatype === 'bool') chip(name, `${c.name}: ${values[0] === '1' ? 'Yes' : 'No'}`, { columns: others });
		else if (c.datatype === 'rating') chip(name, `${c.name}: ${atLeast(Number(values[0]))}`, { columns: others });
		else if (isRanged(c)) {
			const [from, to] = values[0].split('..');
			chip(name, from && to ? `${c.name}: ${from} to ${to}` : from ? `${c.name}: from ${from}` : `${c.name}: up to ${to}`, { columns: others });
		}
		else if (c.datatype === 'comments') chip(name, `${c.name}: ${values[0]}`, { columns: others });
		else
			for (const v of values) {
				const left = values.filter((x) => x !== v);
				chip(`${name}:${v}`, `${c.name}: ${v}`, { columns: left.length ? { ...f.columns, [name]: left } : others });
			}
	}
	return chips;
}

import { savedAgo } from '$lib/reader/position';
import type { IconName } from '$lib/components/Icon.svelte';
import type { BrowseKind, ManagedField } from '$api';

export interface FieldInfo {
	label: string;
	/** What one value is called in a list of suggestions. */
	one: string;
	singular: string;
	plural: string;
	icon: IconName;
	/** The name the suggestions know it by (GET /magic-shelves/values). */
	suggest: string;
	/** The browse list that shows a value's books. */
	browse: BrowseKind;
	/** What a merge means in one line, shown under the tabs. */
	hint: string;
}

export const FIELD_INFO: Record<ManagedField, FieldInfo> = {
	tags: {
		label: 'Tags',
		one: 'Tag',
		singular: 'tag',
		suggest: 'tag',
		plural: 'tags',
		icon: 'tag',
		browse: 'tags',
		hint: 'Fold “cosmos”, “stars” and “astronomy” into “Space”, or split one tag into several.'
	},
	series: {
		label: 'Series',
		one: 'Series',
		singular: 'series',
		suggest: 'series',
		plural: 'series',
		icon: 'layers',
		browse: 'series',
		hint: 'Join spellings of one series. Each book keeps its number in the series.'
	},
	publishers: {
		label: 'Publishers',
		one: 'Publisher',
		singular: 'publisher',
		suggest: 'publisher',
		plural: 'publishers',
		icon: 'building',
		browse: 'publishers',
		hint: 'Join imprints and spellings such as “Tor” and “Tor Books”.'
	},
	languages: {
		label: 'Languages',
		one: 'Language',
		singular: 'language',
		suggest: 'language',
		plural: 'languages',
		icon: 'globe',
		browse: 'languages',
		hint: 'Move books from a wrong language to the right one. Type a language name or code.'
	}
};

export { plural as count } from '$lib/i18n';

/** “SF”, “Sci-Fi” and 4 more. */
export function nameList(names: string[], most = 8): string {
	return names.length > most + 1 ? `${quoted(names.slice(0, most))} and ${names.length - most} more` : join(names, 'and');
}

/** “SF”, “Sci-Fi” or 4 others. */
export function anyOf(names: string[], most = 3): string {
	return names.length > most + 1 ? `${quoted(names.slice(0, most))} or ${names.length - most} others` : join(names, 'or');
}

const quoted = (names: string[]) => names.map((n) => `“${n}”`).join(', ');

function join(names: string[], word: 'and' | 'or'): string {
	if (names.length < 2) return quoted(names);
	const [most, last] = [quoted(names.slice(0, -1)), quoted(names.slice(-1))];
	return word === 'and' ? `${most} and ${last}` : `${most} or ${last}`;
}

/** The names picked so far and what is still typed, each once. A half-typed language is no code yet. */
export function withDraft(field: ManagedField, names: string[], draft: string, several = true): string[] {
	const typed = field === 'languages' ? [] : (field === 'tags' ? draft.split(',') : [draft]).map((t) => t.trim()).filter(Boolean);
	const all = several ? [...names, ...typed] : typed.length ? typed : names;
	const seen = new Set<string>();
	return all.filter((n) => !seen.has(n.toLowerCase()) && seen.add(n.toLowerCase()));
}

/** Without the name a rule gives, which stays as it is anyway. Alone it is a rule to keep it. */
export function withoutOutcome(sources: string[], targets: string[]): string[] {
	if (targets.length !== 1) return sources;
	const rest = sources.filter((s) => s.toLowerCase() !== targets[0].toLowerCase());
	return rest.length ? rest : sources;
}

/** Lowercase without accents, so "émile" matches "emile". */
export function fold(value: string): string {
	return value.normalize('NFD').replace(/\p{M}/gu, '').toLowerCase();
}

/** "2 hours ago" for the server's seconds. */
export const ago = (seconds: number): string => savedAgo(new Date(seconds * 1000).toISOString());

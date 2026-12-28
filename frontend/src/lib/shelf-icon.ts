import type { IconName } from '$lib/components/Icon.svelte';
import { LINE_ICONS, TINTS, type LineIcon } from '$lib/shelf-icons/line-icons';

// Magic shelf icons come from the classic UI: usually an emoji picked in the
// editor, older rows a Bootstrap glyphicon class name (the column default is
// "glyphicon-star"). Glyphicons map to our icon set where there is a match.
const GLYPHICONS: Record<string, IconName> = {
	'glyphicon-star': 'star',
	'glyphicon-star-empty': 'star',
	'glyphicon-book': 'book_open',
	'glyphicon-bookmark': 'shelf',
	'glyphicon-tag': 'tag',
	'glyphicon-tags': 'tag',
	'glyphicon-user': 'user',
	'glyphicon-calendar': 'calendar',
	'glyphicon-time': 'calendar',
	'glyphicon-globe': 'globe',
	'glyphicon-file': 'file',
	'glyphicon-list': 'layers',
	'glyphicon-th-list': 'layers',
	'glyphicon-download': 'download',
	'glyphicon-download-alt': 'download',
	'glyphicon-ok': 'check',
	'glyphicon-lock': 'lock',
	'glyphicon-search': 'search'
};

const PICTOGRAPH = /\p{Extended_Pictographic}|\p{Regional_Indicator}/u;

export type ShelfIcon =
	| { kind: 'emoji'; text: string }
	| { kind: 'icon'; name: IconName }
	| { kind: 'line'; icon: LineIcon; tint: string | null };

// Night Shelf line icons are stored as "ns:<id>" or "ns:<id>:<tint>"
// (cps/magic_shelf.parse_line_icon reads the same).
export const LINE_PREFIX = 'ns:';
const LINE_BY_ID = new Map(LINE_ICONS.map((i) => [i.id, i]));
export const TINT_NAMES = Object.keys(TINTS);

/** The stored value for a line icon. */
export function lineIconValue(id: string, tint: string | null = null): string {
	return `${LINE_PREFIX}${id}${tint ? `:${tint}` : ''}`;
}

/** A line icon value's icon and tint, or null when the value isn't a valid line icon. */
export function parseLineIcon(value: string | null | undefined): { icon: LineIcon; tint: string | null } | null {
	if (!value?.startsWith(LINE_PREFIX)) return null;
	const parts = value.slice(LINE_PREFIX.length).split(':');
	const icon = LINE_BY_ID.get(parts[0]);
	if (!icon || parts.length > 2) return null;
	const tint = parts[1] ?? null;
	if (tint !== null && !(tint in TINTS)) return null;
	return { icon, tint };
}

/** How to show a magic shelf's icon; anything unrecognised falls back to sparkles. */
export function shelfIcon(icon: string | null | undefined): ShelfIcon {
	const value = icon?.trim() ?? '';
	const line = parseLineIcon(value);
	if (line) return { kind: 'line', ...line };
	const glyph = GLYPHICONS[value.replace(/^glyphicon\s+/, '')];
	if (glyph) return { kind: 'icon', name: glyph };
	// A single emoji (possibly a ZWJ sequence or with a variation selector), not free text.
	if ([...value].length <= 8 && PICTOGRAPH.test(value) && !/\p{L}/u.test(value)) {
		return { kind: 'emoji', text: value };
	}
	return { kind: 'icon', name: 'sparkles' };
}

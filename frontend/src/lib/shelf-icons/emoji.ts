import { shelfIcon } from '$lib/shelf-icon';

// Every emoji (Unicode 15.1 and older), loaded on demand: emoji.json is generated from
// emojibase-data by scripts/build-shelf-icons.mjs and only fetched when the picker opens.

export interface Emoji {
	char: string;
	label: string;
	/** Lower-case label, tags and GitHub shortcodes, for search. */
	words: string;
	group: number;
}

export interface EmojiGroup {
	id: number;
	label: string;
	/** A representative emoji for the group tab. */
	char: string;
}

export interface EmojiData {
	groups: EmojiGroup[];
	emoji: Emoji[];
}

const GROUP_LABELS: Record<string, [string, string]> = {
	'smileys-emotion': ['Smileys', '😀'],
	'people-body': ['People', '🧑'],
	'animals-nature': ['Nature', '🌿'],
	'food-drink': ['Food', '🍵'],
	'travel-places': ['Places', '🧭'],
	activities: ['Activities', '🎭'],
	objects: ['Objects', '📚'],
	symbols: ['Symbols', '✨'],
	flags: ['Flags', '🏳️']
};

type Raw = { groups: Record<string, string>; emoji: [string, string, string, number][] };

export function parseEmojiData(raw: Raw): EmojiData {
	const groups: EmojiGroup[] = [];
	for (const [id, key] of Object.entries(raw.groups)) {
		const known = GROUP_LABELS[key];
		if (known) groups.push({ id: Number(id), label: known[0], char: known[1] });
	}
	const emoji = raw.emoji.map(([char, label, words, group]) => ({
		char,
		label,
		words: `${label} ${words}`.toLowerCase(),
		group
	}));
	return { groups, emoji };
}

let loading: Promise<EmojiData> | null = null;
let loaded: EmojiData | null = null;

export function loadEmoji(): Promise<EmojiData> {
	loading ??= import('./emoji.json').then((m) => (loaded = parseEmojiData((m.default ?? m) as unknown as Raw)));
	return loading;
}

/**
 * Emoji whose name or keywords match every word of the query, best first: the exact name,
 * then a whole word of the name, then a word prefix, then a match anywhere.
 */
export function searchEmoji(all: Emoji[], query: string, limit = 400): Emoji[] {
	const terms = query.toLowerCase().trim().split(/\s+/).filter(Boolean);
	if (!terms.length) return all.slice(0, limit);
	const scored: { e: Emoji; score: number; i: number }[] = [];
	all.forEach((e, i) => {
		let score = 0;
		for (const t of terms) {
			const at = e.words.indexOf(t);
			if (at < 0) return;
			const wordStart = at === 0 || e.words[at - 1] === ' ';
			const label = e.label.toLowerCase();
			if (label === t) score += 4;
			else if (label.split(/[\s:-]+/).includes(t)) score += 3;
			else if (wordStart) score += 2;
			else score += 1;
		}
		scored.push({ e, score, i });
	});
	scored.sort((a, b) => b.score - a.score || a.i - b.i);
	return scored.slice(0, limit).map((s) => s.e);
}

/** A readable name for a stored icon value ("Quill · rose", "Magic wand"). */
export function iconLabel(value: string | null | undefined, data: EmojiData | null = loaded): string {
	const shown = shelfIcon(value);
	if (shown.kind === 'line') return shown.icon.label + (shown.tint ? ` · ${shown.tint}` : '');
	if (shown.kind === 'emoji') {
		const label = data?.emoji.find((e) => e.char === shown.text)?.label ?? (shown.text === '🪄' ? 'magic wand' : 'Emoji');
		return label.charAt(0).toUpperCase() + label.slice(1);
	}
	return 'Icon';
}

const PICTOGRAPH = /\p{Extended_Pictographic}|\p{Regional_Indicator}/u;

/** A pasted or typed emoji (one grapheme, no letters), or null. */
export function asEmoji(text: string): string | null {
	const t = text.trim();
	if (!t || /\p{L}|\p{N}/u.test(t.replace(/[\u{1F1E6}-\u{1F1FF}]/gu, ''))) return null;
	const graphemes = [...new Intl.Segmenter(undefined, { granularity: 'grapheme' }).segment(t)];
	return graphemes.length === 1 && PICTOGRAPH.test(t) ? t : null;
}

/** Line icons matching every word of the query, in list order. */
export function searchLineIcons<T extends { id: string; label: string; keywords: string; group: string }>(
	icons: T[],
	query: string
): T[] {
	const terms = query.toLowerCase().trim().split(/\s+/).filter(Boolean);
	if (!terms.length) return icons;
	return icons.filter((i) => {
		const words = `${i.label} ${i.keywords} ${i.id} ${i.group}`.toLowerCase();
		return terms.every((t) => words.includes(t));
	});
}

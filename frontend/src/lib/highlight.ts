/** A piece of text, flagged when it is part of a search match. */
export type Part = { text: string; hit: boolean };

/** Lowercase one character and drop its accents, so "É" compares as "e". */
function foldChar(c: string): string {
	return c.normalize('NFD').replace(/\p{M}/gu, '').toLowerCase() || c;
}

/** The search words worth highlighting: two letters or more, folded. */
export function terms(query: string): string[] {
	return [
		...new Set(
			query
				.split(/\s+/)
				.map((w) => [...w].map(foldChar).join(''))
				.filter((w) => w.length >= 2)
		)
	];
}

/**
 * Split `text` into plain and matching parts for every word in `words`,
 * ignoring case and accents. Returns one plain part when nothing matches.
 */
export function highlight(text: string, words: string[]): Part[] {
	if (!words.length || !text) return [{ text, hit: false }];
	// Fold character by character and remember where each folded char came from,
	// so ranges found in the folded text map back onto the original.
	const chars = [...text];
	let folded = '';
	const origin: number[] = [];
	chars.forEach((c, i) => {
		for (const f of foldChar(c)) {
			folded += f;
			origin.push(i);
		}
	});

	const hit = new Array<boolean>(chars.length).fill(false);
	for (const word of words) {
		let at = folded.indexOf(word);
		while (at !== -1) {
			for (let k = at; k < at + word.length; k++) hit[origin[k]] = true;
			at = folded.indexOf(word, at + word.length);
		}
	}

	const parts: Part[] = [];
	chars.forEach((c, i) => {
		const last = parts[parts.length - 1];
		if (last && last.hit === hit[i]) last.text += c;
		else parts.push({ text: c, hit: hit[i] });
	});
	return parts;
}

/** True when any word in `words` appears in `text`. */
export function matches(text: string, words: string[]): boolean {
	return highlight(text, words).some((p) => p.hit);
}

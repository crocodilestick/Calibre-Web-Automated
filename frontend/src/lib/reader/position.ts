// Where a book opens, and the copy of the place kept in this browser.
//
// The server keeps one bookmark per user, book and format and merges in KOReader
// and Kobo (GET /books/:id/reader answers `start`). This browser also keeps the
// last place it saw, marked synced once the server took it: a place the server
// never acknowledged (offline, tab killed mid-save) is newer than anything it has.

import { dateLocale } from '$lib/i18n';
import type { ReaderPlace, ReaderStart } from '$api/reader';

export interface LocalPosition {
	cfi: string;
	fraction?: number;
	/** ms since epoch */
	t: number;
	synced: boolean;
}

export type OpenAt = { lastLocation: string } | { fraction: number } | { showTextStart: true };

/** Whose places these are: people who share a browser each keep their own. */
let reader: number | null = null;
export function setReader(userId: number | null) {
	reader = userId;
}

const key = (bookId: number, format: string) => `cwa.reader.pos.${reader ?? 'guest'}.${bookId}-${format.toLowerCase()}`;

export function readLocal(bookId: number, format: string): LocalPosition | null {
	try {
		const v = JSON.parse(localStorage.getItem(key(bookId, format)) ?? 'null');
		return v && typeof v.cfi === 'string' ? (v as LocalPosition) : null;
	} catch {
		return null;
	}
}

export function writeLocal(bookId: number, format: string, pos: LocalPosition) {
	try {
		localStorage.setItem(key(bookId, format), JSON.stringify(pos));
	} catch {
		// Private mode: the server copy is all there is.
	}
}

/** Whether this browser's place goes before the server's: the server never got it, and no
 *  other device has saved a newer one since. */
export function localIsNewer(start: ReaderStart | undefined, local: LocalPosition | null, canSave: boolean): boolean {
	if (!local?.cfi) return false;
	if (!canSave) return true;
	const at = start?.at ? Date.parse(start.at) : NaN;
	return !local.synced && !(at > local.t);
}

/** Pick where to open: a local place the server lacks, then the server's, then any local one. */
export function chooseStart(start: ReaderStart | undefined, local: LocalPosition | null, canSave: boolean): OpenAt {
	if (local && localIsNewer(start, local, canSave)) return { lastLocation: local.cfi };
	if (start?.cfi) return { lastLocation: start.cfi };
	if (typeof start?.fraction === 'number' && start.fraction > 0) return { fraction: Math.min(start.fraction, 0.999) };
	if (local?.cfi) return { lastLocation: local.cfi };
	return { showTextStart: true };
}

/** Who saved a place, as a reader would say it. KOSync apps without a name are "KOReader". */
/** A print page label as the book's page list gives it. Project Gutenberg books wrap
 *  their page numbers in braces or brackets ("{185}", "[xii]"); show the number alone. */
export function pageLabelText(label: string | null | undefined): string | null {
	const text = label?.trim();
	if (!text) return null;
	const inner = /^[{[(]\s*([^{}[\]()]+?)\s*[}\])]$/.exec(text);
	return inner ? inner[1] : text;
}

export function placeName(p: Pick<ReaderPlace, 'source' | 'device'>): string {
	if (p.source === 'web') return p.device?.trim() || 'this browser';
	if (p.source === 'kobo') return 'your Kobo';
	return p.device?.trim() || 'KOReader';
}

/** How far through the book a place is, 0..1, when that is known. */
export function placeFraction(p: ReaderPlace | ReaderStart, local: LocalPosition | null = null): number | undefined {
	if (typeof p.fraction === 'number') return p.fraction;
	if (typeof p.percentage === 'number') return p.percentage / 100;
	if (p.cfi && local?.cfi === p.cfi && typeof local.fraction === 'number') return local.fraction;
	return undefined;
}

/** Whether the book opened at the server's newest place (not a place only this browser had). */
function openedAtServer(start: ReaderStart | undefined, openedAt: OpenAt): start is ReaderStart {
	if (!start || start.source === 'none') return false;
	return ('lastLocation' in openedAt && openedAt.lastLocation === start.cfi) || ('fraction' in openedAt && start.fraction != null);
}

/** Places this far apart (as a fraction of the book) are worth asking about. */
export const CONFLICT_GAP = 0.01;

/**
 * Another saved place far enough from where the book opened to offer it: the
 * newest such place, or null. Places on the same device as the opening one, or
 * whose distance is unknown but whose CFI is the same, are not offered.
 */
export function otherPlace(start: ReaderStart | undefined, openedAt: OpenAt, local: LocalPosition | null = null): ReaderPlace | null {
	if (!openedAtServer(start, openedAt)) return null;
	const here = placeFraction(start, local);
	for (const o of start.others ?? []) {
		if (o.source === start.source && (o.device ?? '') === (start.device ?? '')) continue;
		if (o.cfi && o.cfi === start.cfi) continue;
		const there = placeFraction(o, local);
		if (here !== undefined && there !== undefined) {
			if (Math.abs(here - there) > CONFLICT_GAP) return o;
		} else if (o.cfi || there !== undefined) return o;
	}
	return null;
}

/** "2 hours ago", or "" when unknown. */
export function savedAgo(at: string | null | undefined, now = Date.now()): string {
	const t = at ? Date.parse(at) : NaN;
	if (Number.isNaN(t)) return '';
	const s = Math.round((now - t) / 1000);
	const fmt = new Intl.RelativeTimeFormat(dateLocale, { numeric: 'auto' });
	const steps: [number, Intl.RelativeTimeFormatUnit][] = [
		[60, 'second'],
		[60, 'minute'],
		[24, 'hour'],
		[7, 'day'],
		[4.35, 'week'],
		[12, 'month']
	];
	let v = -Math.max(s, 0);
	for (const [n, unit] of steps) {
		if (Math.abs(v) < n) return unit === 'second' ? 'just now' : fmt.format(Math.round(v), unit);
		v /= n;
	}
	return fmt.format(Math.round(v), 'year');
}

/** Words for where the book opened, shown once in the reader. */
export function startNote(start: ReaderStart | undefined, openedAt: OpenAt): string | null {
	if (!openedAtServer(start, openedAt) || start.source === 'web' || start.source === 'none') return null;
	const name = placeName({ source: start.source, device: start.device });
	return start.source === 'kobo' ? `Opened where you left off on ${name}` : `Opened where you left off in ${name}`;
}

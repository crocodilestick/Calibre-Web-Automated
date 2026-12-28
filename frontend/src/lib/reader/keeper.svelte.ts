// Keeps the place in a PDF, DjVu or audio book: in this browser at once, on the server a
// moment later. The book reader (FlowReader) has its own, tied to foliate's events.
import { reader, type ReaderBook } from '$api';
import { localIsNewer, readLocal, writeLocal } from './position';

/** "page:12" or "time:73.5" as its number, or null for another kind of place. */
export function placeNumber(place: string | undefined, unit: 'page' | 'time'): number | null {
	const m = place?.match(/^(page|time):(\d+(?:\.\d+)?)$/);
	return m && m[1] === unit ? Number(m[2]) : null;
}

export class PlaceKeeper {
	/** The last save didn't reach the server; this browser still has the place. */
	offline = $state(false);
	/** How far into the book the last noted place is, 0 to 1. */
	fraction: number | undefined;
	#book: ReaderBook;
	#place = '';
	#timer: ReturnType<typeof setTimeout> | undefined;
	#wait: number;

	constructor(book: ReaderBook, wait = 1500) {
		this.#book = book;
		this.#wait = wait;
	}

	/** Where to open: this browser's place when the server never got it, else the server's. */
	start(): { place?: string; fraction?: number } {
		const { book_id, format, start, can_save } = this.#book;
		const local = readLocal(book_id, format);
		if (local && localIsNewer(start, local, can_save)) return { place: local.cfi, fraction: local.fraction };
		if (start.source === 'none') return local ? { place: local.cfi, fraction: local.fraction } : {};
		return { place: start.cfi, fraction: start.fraction ?? (start.percentage === undefined ? undefined : start.percentage / 100) };
	}

	note(place: string, fraction: number) {
		this.fraction = Math.min(Math.max(fraction, 0), 1);
		if (place === this.#place) return;
		this.#place = place;
		const { book_id, format } = this.#book;
		writeLocal(book_id, format, { cfi: place, fraction: Math.min(Math.max(fraction, 0), 1), t: Date.now(), synced: false });
		// Not reset by each note: audio notes its place all the time.
		this.#timer ??= setTimeout(() => this.#save(), this.#wait);
	}

	/** Saves now, also while the page is closing. */
	flush = () => {
		if (this.#timer !== undefined) this.#save(true);
	};

	async #save(keepalive = false) {
		clearTimeout(this.#timer);
		this.#timer = undefined;
		const { book_id, format, can_save } = this.#book;
		const local = readLocal(book_id, format);
		if (!can_save || !local) return;
		try {
			await reader.save(book_id, { format, cfi: local.cfi, fraction: local.fraction }, keepalive);
			const now = readLocal(book_id, format);
			if (now?.cfi === local.cfi) writeLocal(book_id, format, { ...now, synced: true });
			this.offline = false;
		} catch (e) {
			console.warn('Saving the place failed', e);
			this.offline = true;
		}
	}
}

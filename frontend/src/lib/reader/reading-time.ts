/**
 * Counts the time a book is really being read and reports it to the server, for "My reading".
 *
 * A second counts while the page is visible and something happened in the last IDLE minutes: a
 * page turned, a key, a touch. A book left open on the desk stops counting. An audiobook counts
 * while it plays, also with the screen off. After a pause of GAP a new sitting begins.
 */
import { reader, type ReaderBook } from '$api';

export const IDLE = 5 * 60_000;
export const GAP = 30 * 60_000;
const STEP = 5_000;
const SEND_EVERY = 60_000;

export interface Sitting {
	key: string;
	/** Seconds since the sitting began, and how many of them were read. */
	elapsed: number;
	seconds: number;
}

/** The counting on its own: times go in, a sitting comes out. */
export class ReadingTime {
	#start = 0;
	#last = 0;
	#touched = 0;
	#read = 0;
	#key = '';

	constructor(
		private newKey: () => string,
		now: number
	) {
		this.#begin(now);
	}

	#begin(now: number) {
		this.#key = this.newKey();
		this.#start = this.#last = this.#touched = now;
		this.#read = 0;
	}

	/** The reader did something. */
	touch(now: number) {
		if (now - this.#touched > GAP) this.#begin(now);
		this.#touched = now;
	}

	/** Called every few seconds. `on`: the book is in view, or playing. */
	step(now: number, on: boolean) {
		const from = this.#last;
		this.#last = now;
		// A long gap between two steps is a computer that slept, not reading.
		if (!on || now - from > STEP * 4) return;
		this.#read += Math.max(0, Math.min(now, this.#touched + IDLE) - from);
	}

	sitting(now: number): Sitting {
		return {
			key: this.#key,
			elapsed: Math.max(0, Math.round((now - this.#start) / 1000)),
			seconds: Math.round(Math.min(this.#read, now - this.#start) / 1000)
		};
	}
}

const randomKey = () =>
	Array.from(crypto.getRandomValues(new Uint8Array(12)), (b) => b.toString(16).padStart(2, '0')).join('');

/** Starts counting; the returned function stops it. `playing` is for audiobooks. */
export function timeReading(
	book: Pick<ReaderBook, 'book_id' | 'can_save'>,
	fraction: () => number | undefined,
	playing?: () => boolean
): () => void {
	if (!book.can_save) return () => {};
	const time = new ReadingTime(randomKey, Date.now());
	let sent = '';
	let sentAt = Date.now();
	let place = fraction();

	const step = () => {
		const now = Date.now();
		// Pages turn inside a frame, where this page hears no events: a new place is the sign.
		const at = fraction();
		if (at !== place || playing?.()) time.touch(now);
		place = at;
		time.step(now, playing ? playing() : document.visibilityState === 'visible');
	};
	const send = (keepalive = false) => {
		const s = time.sitting(Date.now());
		const mark = `${s.key}:${s.seconds}`;
		if (s.seconds < 10 || mark === sent) return;
		sent = mark;
		sentAt = Date.now();
		const at = fraction();
		reader
			.session(
				book.book_id,
				{ ...s, ...(at === undefined ? {} : { fraction: Math.min(Math.max(at, 0), 1) }) },
				keepalive
			)
			.catch((e) => {
				sent = ''; // counted again in the next report
				console.warn('Saving the reading time failed', e);
			});
	};

	const timer = setInterval(() => {
		step();
		if (Date.now() - sentAt >= SEND_EVERY) send();
	}, STEP);
	const touch = () => time.touch(Date.now());
	const leave = () => {
		step();
		send(true);
	};
	const onVisible = () => {
		if (document.visibilityState === 'visible') {
			// The hidden time stays out.
			time.step(Date.now(), false);
			touch();
		} else {
			time.step(Date.now(), true);
			send(true);
		}
	};
	const signs = ['pointerdown', 'keydown', 'wheel'] as const;
	for (const s of signs) window.addEventListener(s, touch, { passive: true });
	document.addEventListener('visibilitychange', onVisible);
	window.addEventListener('pagehide', leave);
	return () => {
		clearInterval(timer);
		leave();
		for (const s of signs) window.removeEventListener(s, touch);
		document.removeEventListener('visibilitychange', onVisible);
		window.removeEventListener('pagehide', leave);
	};
}

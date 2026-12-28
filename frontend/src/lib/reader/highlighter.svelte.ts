// The highlights of the book that is open: making, changing and deleting them. The readers
// draw the marks and report selections and taps; HighlightTools.svelte shows the menu, the
// card and Undo.
import { highlights, koreader } from '$api';
import { copyText } from '$lib/clipboard';
import { lastColor, rememberColor, toMark, toMarks, type HighlightColor, type Selected } from './highlights';
import type { Mark } from './marks';

export interface HighlighterHooks {
	/** The book and the file that is open. */
	book(): { book_id: number; format: string; can_save: boolean } | null | undefined;
	/** The chapter some selected words are in, and how far into the book, 0 to 1. */
	where(selected: Selected): { chapter: string; fraction: number };
	clearSelection(): void;
}

const isLow = (y: number) => y > window.innerHeight * 0.6;

export class Highlighter {
	/** Highlights in this book, from here and other devices. Raw: a changed one is a new object. */
	marks = $state.raw<Mark[]>([]);
	shown = $state.raw<Mark | null>(null);
	/** The shown highlight's note is to be written. */
	writing = $state(false);
	selected = $state.raw<Selected | null>(null);
	busy = $state(false);
	/** The shown highlight is low on the page, so its card goes to the top. */
	cardOnTop = $state(false);
	/** The highlight just deleted, for Undo. */
	deleted = $state.raw<Mark | null>(null);
	/** A line shown for a few seconds. */
	said = $state<string | null>(null);
	#undoTimer: ReturnType<typeof setTimeout> | undefined;
	#sayTimer: ReturnType<typeof setTimeout> | undefined;
	#hooks: HighlighterHooks;

	constructor(hooks: HighlighterHooks) {
		this.#hooks = hooks;
	}

	load() {
		const book = this.#hooks.book();
		if (!book) return;
		koreader
			.bookHighlights(book.book_id, {}, book.format)
			.then((r) => {
				if (this.#hooks.book()?.book_id === book.book_id) this.marks = toMarks(r.items);
			})
			.catch(() => {});
	}

	say(text: string) {
		this.said = text;
		clearTimeout(this.#sayTimer);
		this.#sayTimer = setTimeout(() => (this.said = null), 4000);
	}

	/** Words were selected, or no longer are. */
	select(s: Selected | null) {
		if (!this.#hooks.book()?.can_save) return;
		this.selected = s;
		if (s) this.shown = null;
	}

	/** Opens a highlight that ends `y` pixels down the window. */
	open(mark: Mark, y: number) {
		this.cardOnTop = isLow(y);
		this.writing = false;
		this.shown = mark;
	}

	/** Escape: false when there was nothing of the highlighter's to close. */
	dismiss(): boolean {
		if (this.selected) this.#hooks.clearSelection();
		else if (this.shown) this.shown = null;
		else return false;
		return true;
	}

	/** Runs one change on the server; false, and a line saying so, when it fails. */
	async #change(what: string, run: () => Promise<unknown>): Promise<boolean> {
		if (this.busy) return false;
		this.busy = true;
		try {
			await run();
			return true;
		} catch (e) {
			console.warn(what, e);
			this.say(`${what}. Check the connection and try again.`);
			return false;
		} finally {
			this.busy = false;
		}
	}

	async highlight(color: HighlightColor = lastColor(), write = false) {
		const s = this.selected;
		const book = this.#hooks.book();
		if (!s || !book) return;
		const { book_id, format } = book;
		const { chapter, fraction } = this.#hooks.where(s);
		await this.#change('The highlight was not saved', async () => {
			const made = toMark(await highlights.create(book_id, { format, cfi: s.cfi, text: s.text, color, chapter, fraction: Math.min(Math.max(fraction, 0), 1) }));
			if (this.#hooks.book()?.book_id !== book_id) return;
			rememberColor(color);
			this.marks = [...this.marks.filter((m) => m.id !== made.id), made];
			this.#hooks.clearSelection();
			this.#dropDeleted();
			this.writing = write;
			this.cardOnTop = isLow(s.box.bottom);
			this.shown = write ? made : null;
		});
	}

	#replace(old: Mark, now: Mark) {
		this.marks = this.marks.map((m) => (m === old ? now : m));
		if (this.shown === old) this.shown = now;
	}

	async recolor(color: HighlightColor) {
		const m = this.shown;
		if (!m?.id) return;
		const id = m.id;
		if (await this.#change('The colour was not changed', () => highlights.update(id, { color }))) {
			rememberColor(color);
			this.#replace(m, { ...m, color });
		}
	}

	async saveNote(text: string): Promise<boolean> {
		const m = this.shown;
		if (!m?.id) return false;
		const id = m.id;
		const ok = await this.#change('The note was not saved', () => highlights.update(id, { note: text }));
		if (ok) this.#replace(m, { ...m, note: text || null });
		return ok;
	}

	async remove() {
		const m = this.shown;
		if (!m?.id) return;
		const id = m.id;
		if (!(await this.#change('The highlight was not deleted', () => highlights.remove(id)))) return;
		this.marks = this.marks.filter((x) => x !== m);
		this.shown = null;
		this.deleted = m;
		clearTimeout(this.#undoTimer);
		this.#undoTimer = setTimeout(() => this.#dropDeleted(), 8000);
	}

	#dropDeleted() {
		clearTimeout(this.#undoTimer);
		this.deleted = null;
	}

	async undo() {
		const m = this.deleted;
		if (!m?.id) return;
		const id = m.id;
		if (await this.#change('The highlight was not brought back', () => highlights.restore(id))) {
			this.marks = [...this.marks, m];
			this.#dropDeleted();
		}
	}

	async copy() {
		const text = this.selected?.text;
		if (!text) return;
		try {
			await copyText(text);
		} catch {
			return this.say('The browser did not allow copying.');
		}
		this.#hooks.clearSelection();
		this.say('Copied');
	}
}

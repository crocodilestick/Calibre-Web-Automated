import { SvelteSet } from 'svelte/reactivity';
import { BULK_MAX } from '$api';

/** Fetches one page of the list on screen, for "select all N". */
export type PageFetcher = (page: number, perPage: number) => Promise<{ items: { id: number }[]; pages: number }>;

/** The whole list behind the grid: its size and a way to read every page of it. */
export interface MatchingSource {
	total: number;
	fetch: PageFetcher;
}

/** Modifier keys of a click, as far as selection cares. */
export interface ClickMods {
	shiftKey?: boolean;
	ctrlKey?: boolean;
	metaKey?: boolean;
}

/**
 * Multi-select over book lists. BookGrid registers the ids it shows; Spine and
 * BookCard pass clicks here while selection mode is on; the SelectionBar in the
 * (app) layout acts on the chosen ids.
 *
 * Clicks work like a file manager: a plain or ctrl/cmd click toggles one book and
 * becomes the anchor; a shift click sets every book between the anchor and the
 * clicked one to the anchor's state (selected or not).
 */
class SelectionState {
	active = $state(false);
	/** Insertion-ordered, so "the order you picked them" is meaningful. */
	readonly ids = new SvelteSet<number>();
	/** Ids of the books on screen, in screen order. */
	pageIds = $state<number[]>([]);
	/** The whole list behind the page, when the page offers it. */
	matching = $state<MatchingSource | null>(null);
	/** Last book clicked without shift; ranges start here. */
	anchor = $state<number | null>(null);
	/** A "select all N" fetch in flight. */
	loadingAll = $state(false);
	/** Set when a selection hit BULK_MAX and some books were left out. */
	capped = $state(false);

	get count() {
		return this.ids.size;
	}

	get allOnPage() {
		return this.pageIds.length > 0 && this.pageIds.every((id) => this.ids.has(id));
	}

	has(id: number) {
		return this.ids.has(id);
	}

	start() {
		this.active = true;
	}

	private add(id: number) {
		if (this.ids.has(id)) return true;
		if (this.ids.size >= BULK_MAX) {
			this.capped = true;
			return false;
		}
		this.ids.add(id);
		return true;
	}

	toggle(id: number) {
		if (this.ids.has(id)) this.ids.delete(id);
		else this.add(id);
		this.anchor = id;
	}

	/** A click on a book in selection mode. */
	click(id: number, mods: ClickMods = {}) {
		const anchor = this.anchor;
		if (mods.shiftKey && anchor !== null && anchor !== id) {
			const from = this.pageIds.indexOf(anchor);
			const to = this.pageIds.indexOf(id);
			if (from !== -1 && to !== -1) {
				const on = this.ids.has(anchor);
				const [lo, hi] = from < to ? [from, to] : [to, from];
				// Walk away from the anchor so a cap keeps the books nearest to it.
				const range = this.pageIds.slice(lo, hi + 1);
				if (from > to) range.reverse();
				for (const r of range) {
					if (on) {
						if (!this.add(r)) break;
					} else this.ids.delete(r);
				}
				// The anchor stays put, so a second shift click re-draws the range from it.
				return;
			}
		}
		this.toggle(id);
	}

	selectPage() {
		for (const id of this.pageIds) if (!this.add(id)) break;
	}

	clearPage() {
		for (const id of this.pageIds) this.ids.delete(id);
	}

	/** Flip every book on the page. */
	invertPage() {
		for (const id of this.pageIds) {
			if (this.ids.has(id)) this.ids.delete(id);
			else this.add(id);
		}
	}

	/** Every book in the list behind the page (all pages), up to BULK_MAX. */
	async selectAllMatching() {
		const source = this.matching;
		if (!source || this.loadingAll) return;
		this.loadingAll = true;
		try {
			this.selectPage();
			const perPage = 200;
			let page = 1;
			let pages = 1;
			do {
				const res = await source.fetch(page, perPage);
				pages = res.pages;
				for (const b of res.items) if (!this.add(b.id)) return;
				page += 1;
			} while (page <= pages && this.ids.size < BULK_MAX);
			if (source.total > BULK_MAX) this.capped = true;
		} finally {
			this.loadingAll = false;
		}
	}

	/** Replace the selection (e.g. to keep only failures). */
	set(ids: Iterable<number>) {
		this.ids.clear();
		for (const id of ids) this.add(id);
	}

	clear() {
		this.ids.clear();
		this.anchor = null;
		this.capped = false;
	}

	/** Leave selection mode and forget the selection. */
	exit() {
		this.active = false;
		this.clear();
	}
}

export const selection = new SelectionState();

/**
 * "Edit one by one": the selected books queued for the edit page. The edit page shows
 * where you are (3 of 12) and moves on with Save & next or Skip; when the last book is
 * done the queue ends and you return to the list you started from with a summary.
 *
 * Kept in sessionStorage so a reload of the edit page keeps your place.
 */

const KEY = 'cwa.editQueue';

export type QueueOutcome = 'saved' | 'skipped';

interface Stored {
	ids: number[];
	index: number;
	outcomes: Record<number, QueueOutcome>;
	returnTo: string;
}

export interface QueueSummary {
	total: number;
	saved: number;
	skipped: number;
	/** Ended early with End queue. */
	stopped: boolean;
}

function read(): Stored | null {
	if (typeof sessionStorage === 'undefined') return null;
	try {
		const raw = JSON.parse(sessionStorage.getItem(KEY) ?? 'null');
		if (raw && Array.isArray(raw.ids) && raw.ids.length && typeof raw.index === 'number') return raw;
	} catch {
		/* a broken entry is the same as none */
	}
	return null;
}

class EditQueue {
	ids = $state<number[]>([]);
	index = $state(0);
	outcomes = $state<Record<number, QueueOutcome>>({});
	returnTo = $state('/');
	/** Shown once on the list page after the queue ends. */
	summary = $state<QueueSummary | null>(null);

	constructor() {
		const s = read();
		if (s) {
			this.ids = s.ids;
			this.index = Math.min(Math.max(s.index, 0), s.ids.length - 1);
			this.outcomes = s.outcomes ?? {};
			this.returnTo = s.returnTo || '/';
		}
	}

	get active() {
		return this.ids.length > 0;
	}

	get total() {
		return this.ids.length;
	}

	get current() {
		return this.ids[this.index] ?? null;
	}

	get isLast() {
		return this.index >= this.ids.length - 1;
	}

	/** Books given an outcome so far (saved or skipped). */
	get handled() {
		return Object.keys(this.outcomes).length;
	}

	has(id: number) {
		return this.ids.includes(id);
	}

	private persist() {
		if (typeof sessionStorage === 'undefined') return;
		if (!this.active) sessionStorage.removeItem(KEY);
		else
			sessionStorage.setItem(
				KEY,
				JSON.stringify({ ids: this.ids, index: this.index, outcomes: this.outcomes, returnTo: this.returnTo })
			);
	}

	start(ids: number[], returnTo: string) {
		this.ids = [...new Set(ids)];
		this.index = 0;
		this.outcomes = {};
		this.returnTo = returnTo;
		this.summary = null;
		this.persist();
	}

	/** Point the queue at a book in it (e.g. after navigating there directly). */
	focus(id: number) {
		const i = this.ids.indexOf(id);
		if (i !== -1 && i !== this.index) {
			this.index = i;
			this.persist();
		}
	}

	/** Record the current book's outcome and move on. Returns the next id, or null at the end. */
	advance(outcome: QueueOutcome): number | null {
		const id = this.current;
		// A save beats an earlier skip of the same book; a later skip doesn't undo a save.
		if (id !== null && !(outcome === 'skipped' && this.outcomes[id] === 'saved'))
			this.outcomes = { ...this.outcomes, [id]: outcome };
		if (this.isLast) {
			this.finish(false);
			return null;
		}
		this.index += 1;
		this.persist();
		return this.current;
	}

	back(): number | null {
		if (this.index === 0) return null;
		this.index -= 1;
		this.persist();
		return this.current;
	}

	/** End the queue, leaving a summary for the list page. */
	finish(stopped: boolean) {
		const values = Object.values(this.outcomes);
		this.summary = {
			total: this.ids.length,
			saved: values.filter((v) => v === 'saved').length,
			skipped: values.filter((v) => v === 'skipped').length,
			stopped
		};
		this.ids = [];
		this.index = 0;
		this.outcomes = {};
		this.persist();
	}

	dismissSummary() {
		this.summary = null;
	}
}

export const editQueue = new EditQueue();

import { review } from '$api';

/** What waits for an admin: books hidden until approved, download requests, Hardcover matches and
 *  duplicates. For the notices beside Review in the sidebar, its tabs, and the note in Settings > Import. Admins only; stays at its last value when it can't load. */
class ReviewQueue {
	holding = $state(false);
	held = $state(0);
	requests = $state(0);
	/** What children asked for and uploaded; null when there is no child's account. */
	kids = $state<number | null>(null);
	/** Hardcover matches to look at; null when Hardcover isn't in use. */
	hardcover = $state<number | null>(null);
	duplicates = $state(0);

	/** Beside Review in the sidebar. Duplicates have their own link and count there. */
	get waiting() {
		return this.held + this.requests + (this.kids ?? 0) + (this.hardcover ?? 0);
	}

	async refresh() {
		try {
			const s = await review.summary();
			this.holding = s.holding;
			this.held = s.held;
			this.requests = s.requests;
			this.kids = s.kids;
			this.hardcover = s.hardcover;
			this.duplicates = s.duplicates;
		} catch {
			// The Review page itself says what is wrong.
		}
	}
}

export const reviewQueue = new ReviewQueue();

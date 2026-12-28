// The one line at the bottom of the Metadata manager that says what happened, with Undo.
import { invalidate } from '$app/navigation';
import { metadataManager, type ManagedField } from '$api';
import { plural } from '$lib/i18n';

interface Notice {
	text: string;
	tone: 'ok' | 'error';
	/** The change to undo. */
	undo?: { field: ManagedField; change: number };
}

export const notice = $state<{ now: Notice | null; undoing: boolean }>({ now: null, undoing: false });

export function say(text: string, undo?: { field: ManagedField; change: number | null }) {
	notice.now = { text, tone: 'ok', undo: undo?.change ? { field: undo.field, change: undo.change } : undefined };
}

export function sayError(e: unknown) {
	notice.now = { text: e instanceof Error ? e.message : String(e), tone: 'error' };
}

/** Undoes a change and says how it went. */
export async function undo(field: ManagedField, change: number) {
	if (notice.undoing) return;
	notice.undoing = true;
	try {
		const r = await metadataManager.undo(field, change);
		const books = plural(r.books_changed, 'book');
		say(
			r.skipped
				? `Undone on ${books}. ${plural(r.skipped, 'book was', 'books were')} edited or deleted since, and left as is.`
				: `Undone on ${books}.`
		);
		await invalidate('app:metadata');
	} catch (e) {
		sayError(e);
	} finally {
		notice.undoing = false;
	}
}

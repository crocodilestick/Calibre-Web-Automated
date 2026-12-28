// Saving the book edit page: text fields first, then a cover that "Apply selected"
// staged from an online metadata result. The cover endpoint replaces cover.jpg for
// good, so it only runs on Save, never on Apply.
import type { BookDetail } from '$api';
import type { BookEdit } from '$lib/api/edit';

export interface StagedSave {
	/** Changed text fields, or none. */
	fields: BookEdit | null;
	/** Cover image URL held until Save, or none. */
	cover: string | null;
}

export interface SaveCalls {
	update: (changes: BookEdit) => Promise<BookDetail>;
	setCover: (url: string) => Promise<BookDetail>;
}

export type StagedResult =
	/** Everything that was asked for is saved; `book` is the server's latest copy. */
	| { ok: true; book: BookDetail | null; coverSaved: boolean }
	/** The text fields failed; nothing was written, the cover is still staged. */
	| { ok: false; stage: 'fields'; error: unknown }
	/** The text fields saved (`book`, or null when there were none) but the cover did not. */
	| { ok: false; stage: 'cover'; book: BookDetail | null; error: unknown };

export async function saveStaged(s: StagedSave, calls: SaveCalls): Promise<StagedResult> {
	let book: BookDetail | null = null;
	if (s.fields && Object.keys(s.fields).length) {
		try {
			book = await calls.update(s.fields);
		} catch (error) {
			return { ok: false, stage: 'fields', error };
		}
	}
	if (!s.cover) return { ok: true, book, coverSaved: false };
	try {
		return { ok: true, book: await calls.setCover(s.cover), coverSaved: true };
	} catch (error) {
		return { ok: false, stage: 'cover', book, error };
	}
}

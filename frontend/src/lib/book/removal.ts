// What an account may do in the Remove popup (RemoveDialog.svelte).
import type { LibraryChoice } from '$api';
import { libraryLabel } from '$lib/state/library';

export type Removal =
	/** Out of one library; every other one keeps the book. */
	| { kind: 'library'; library: LibraryChoice; label: string; help: string }
	/** Hidden for this account only, for a child that can't change a shared library. */
	| { kind: 'hide'; label: string; help: string }
	/** Gone for everybody, with its files. */
	| { kind: 'delete'; label: string; help: string };

export interface Account {
	isChild: boolean;
	isAdmin: boolean;
	canDelete: boolean;
	/** CWA has libraries, so deleting is worth telling apart from removing. */
	hasLibraries: boolean;
}

/** The choices for `count` books that are in `libraries`, the mildest first. */
export function removals(libraries: LibraryChoice[], account: Account, count = 1, hidden = false): Removal[] {
	const one = count === 1;
	const order = { own: 0, shared: 1, person: 2 };
	const list: Removal[] = libraries
		.filter((l) => l.can_change)
		.sort((a, b) => order[a.kind] - order[b.kind])
		.map((library) => ({
			kind: 'library',
			library,
			label:
				library.kind === 'own' ? 'Remove from my library' : library.kind === 'person' ? `Remove from ${library.name}’s library` : `Remove from ${library.name}`,
			help:
				library.kind === 'own'
					? account.isChild
						? one ? 'Nobody else notices. You can ask for it again.' : 'Nobody else notices. You can ask for them again.'
						: one ? 'Everybody else keeps it, and you can add it back.' : 'Everybody else keeps them, and you can add them back.'
					: library.kind === 'shared'
						? `For everybody who uses ${library.name}. Their own libraries don’t change.`
						: one ? `Only ${library.name} loses it.` : `Only ${library.name} loses them.`
		}));
	if (account.isChild && !hidden && libraries.some((l) => !l.can_change))
		list.push({ kind: 'hide', label: 'Hide for me', help: one ? 'Nobody else notices. Bring it back from Hidden.' : 'Nobody else notices. Bring them back from Hidden.' });
	if (account.canDelete && !deleteBlockedBy(libraries, account).length)
		list.push({
			kind: 'delete',
			label: account.hasLibraries ? 'Delete from CWA' : count === 1 ? 'Delete book' : 'Delete books',
			help: account.hasLibraries ? 'For everybody, with all files. This can’t be undone.' : 'With all files. This can’t be undone.'
		});
	return list;
}

/** The people whose copy keeps this account from deleting a book. An administrator may always. */
export function deleteBlockedBy(libraries: LibraryChoice[], account: Account): string[] {
	return account.isAdmin ? [] : libraries.filter((l) => l.kind === 'person').map(libraryLabel);
}

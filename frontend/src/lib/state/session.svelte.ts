import { chosenLibrary, type LibraryChoiceValue, type MagicShelf, type Shelf, type User } from '$api';

/** What the library menu offers. A child has one place with everything it may see ("My books",
 *  see everyBook) and the shared libraries, but no separate library of its own. */
export function menuLibraries(user: User | null) {
	const all = user?.libraries ?? [];
	return user?.is_child ? all.filter((l) => l.kind !== 'own') : all;
}

/** App-wide session state, filled by the (app) layout load. */
class SessionState {
	user = $state<User | null>(null);
	shelves = $state<Shelf[]>([]);
	magicShelves = $state<MagicShelf[]>([]);
	/** What this browser chose in the library menu. */
	libraryChoice = $state<LibraryChoiceValue>(chosenLibrary());

	get loggedIn() {
		return this.user !== null && !this.user.anonymous;
	}

	get menuLibraries() {
		return menuLibraries(this.user);
	}

	/** The name of the view that shows every book this account may see. */
	get everyBook() {
		return this.user?.is_child && !this.user.anonymous ? 'My books' : 'All books';
	}

	/** The library the lists show, or null for every book. */
	get library() {
		const id = this.libraryChoice ?? this.user?.default_library;
		return this.user?.libraries?.find((l) => l.id === id) ?? null;
	}

	get libraryId() {
		return this.library?.id ?? null;
	}

	/** What the Remove popup needs to know about you. */
	get removalAccount() {
		return {
			isChild: !!this.user?.is_child,
			isAdmin: this.can('admin'),
			canDelete: this.can('delete_books'),
			hasLibraries: !!this.user?.library_targets?.length
		};
	}

	/** Your own library, when you have one. */
	get myLibrary() {
		return this.user?.library_targets?.find((l) => l.kind === 'own') ?? null;
	}

	can(role: keyof User['role']) {
		return this.user?.role[role] ?? false;
	}

	clear() {
		this.user = null;
		this.shelves = [];
		this.magicShelves = [];
	}
}

export const session = new SessionState();

import type { MagicShelf, Shelf } from '$api';
import { session } from '$lib/state/session.svelte';

// Mirrors of the backend checks in cps/shelf.py and cps/api/shelves.py, so the UI only
// offers what the server will allow.

/** check_shelf_edit_permissions: a private shelf by its owner; a public one with the edit-shelves role. */
export function canEditShelf(shelf: Shelf): boolean {
	if (!session.loggedIn) return false;
	return shelf.is_public ? session.can('edit_shelfs') : shelf.is_owner;
}

/** update_magic_shelf: the owner or an admin. */
export function canEditMagic(shelf: MagicShelf): boolean {
	return session.loggedIn && (shelf.is_owner || session.can('admin'));
}

/** delete_magic_shelf: the owner, or the edit-shelves role; never a system shelf. */
export function canDeleteMagic(shelf: MagicShelf): boolean {
	return session.loggedIn && !shelf.is_system && (shelf.is_owner || session.can('edit_shelfs'));
}

/** _set_magic_hidden: other users' shelves, or the user's own system shelves. */
export function canHideMagic(shelf: MagicShelf): boolean {
	return session.loggedIn && (!shelf.is_owner || shelf.is_system);
}

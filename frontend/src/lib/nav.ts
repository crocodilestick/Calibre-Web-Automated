import type { SidebarKey } from '$api';
import type { IconName } from '$lib/components/Icon.svelte';

/** Browse lists in the sidebar, in the classic order; each hides with its sidebar bit. */
export const BROWSE: { key: SidebarKey; kind: string; label: string; icon: IconName }[] = [
	{ key: 'author', kind: 'authors', label: 'Authors', icon: 'feather' },
	{ key: 'series', kind: 'series', label: 'Series', icon: 'layers' },
	{ key: 'category', kind: 'tags', label: 'Tags', icon: 'tag' },
	{ key: 'publisher', kind: 'publishers', label: 'Publishers', icon: 'building' },
	{ key: 'language', kind: 'languages', label: 'Languages', icon: 'globe' },
	{ key: 'rating', kind: 'ratings', label: 'Ratings', icon: 'star' },
	{ key: 'format', kind: 'formats', label: 'Formats', icon: 'file' }
];

/** Reading lists; personal ones are hidden from guests, as in the classic sidebar. */
export const LISTS: { key: SidebarKey; kind: string; label: string; icon: IconName; personal?: boolean }[] = [
	{ key: 'hot', kind: 'hot', label: 'Hot books', icon: 'flame' },
	{ key: 'best_rated', kind: 'rated', label: 'Best rated', icon: 'award' },
	{ key: 'random', kind: 'discover', label: 'Discover', icon: 'compass' },
	{ key: 'read_and_unread', kind: 'read', label: 'Read', icon: 'circle_check', personal: true },
	{ key: 'read_and_unread', kind: 'unread', label: 'Unread', icon: 'bookmark', personal: true },
	{ key: 'archived', kind: 'archived', label: 'Hidden', icon: 'eye_off', personal: true },
	{ key: 'download', kind: 'downloads', label: 'Downloaded', icon: 'download', personal: true }
];

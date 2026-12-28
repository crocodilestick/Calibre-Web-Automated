import type { BookDownload } from '$api';

/** What to call a request in a list: its title, else the source's own id for it. */
export const requestName = (d: BookDownload) => d.title || `${d.source?.name ?? 'Request'} #${d.item_id || d.id}`;

const LABEL: Record<BookDownload['state'], string> = {
	waiting_approval: 'Waiting for an admin’s OK',
	looking: 'Looking for it',
	queued: 'Queued',
	downloading: 'Downloading',
	transferring: 'Handing over',
	importing: 'Importing',
	in_review: 'Waiting for review',
	in_library: 'In library',
	failed: 'Failed',
	declined: 'Declined',
	cancelled: 'Cancelled'
};

/** Where a request stands, in words. */
export function requestLabel(d: BookDownload) {
	if (!d.source && d.state === 'waiting_approval') return 'Asked an admin';
	if (d.state === 'downloading' && d.progress !== null && d.progress < 1) return `Downloading ${Math.round(d.progress * 100)}%`;
	return LABEL[d.state];
}

/** How many requests the Tasks page loads: as many as the server sends at once, for the search. */
export const DOWNLOADS_LISTED = 200;

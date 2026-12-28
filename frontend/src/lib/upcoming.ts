import type { UpcomingBook, UpcomingFound } from '$api';

/** A YYYY-MM-DD date as people write it, without shifting it to another time zone. */
export function dayName(iso: string): string {
	const [y, m, d] = iso.split('-').map(Number);
	const far = y !== new Date().getFullYear();
	return new Date(y, m - 1, d).toLocaleDateString([], { day: 'numeric', month: 'long', year: far ? 'numeric' : undefined });
}

export function releaseLabel(b: Pick<UpcomingBook | UpcomingFound, 'release_date' | 'date_rough' | 'out'>): string {
	if (!b.release_date) return b.out ? 'Already out' : 'No date yet';
	if (b.date_rough) return b.out ? `Out since ${b.release_date.slice(0, 4)}` : `Some time in ${b.release_date.slice(0, 4)}`;
	return `${b.out ? 'Out since' : 'Out'} ${dayName(b.release_date)}`;
}

/** What CWA does next for a book it is looking for. */
export function nextStep(b: UpcomingBook): string {
	if (!b.searchable) return b.out ? 'No download source to search: someone has to add it' : '';
	if (!b.next_try) return '';
	const next = new Date(b.next_try);
	const days = Math.round((new Date(next).setHours(0, 0, 0, 0) - new Date().setHours(0, 0, 0, 0)) / 86_400_000);
	const when = next <= new Date() ? 'in a moment' : days <= 0 ? 'later today' : days === 1 ? 'tomorrow' : `on ${next.toLocaleDateString([], { day: 'numeric', month: 'long' })}`;
	return `${b.tries ? 'Next search' : 'First search'} ${when}`;
}

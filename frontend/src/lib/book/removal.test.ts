import { describe, expect, it, vi } from 'vitest';
import type { LibraryChoice } from '$api';

vi.mock('$lib/state/library', () => ({ libraryLabel: (l: LibraryChoice) => (l.kind === 'own' ? 'My library' : l.name) }));
const { deleteBlockedBy, removals } = await import('./removal');

const lib = (kind: LibraryChoice['kind'], name: string, can_change = true): LibraryChoice => ({ id: name.length, name, icon: '', kind, is_private: false, can_change });
const adult = { isChild: false, isAdmin: false, canDelete: true, hasLibraries: true };
const child = { ...adult, isChild: true, canDelete: false };
const labels = (...args: Parameters<typeof removals>) => removals(...args).map((r) => r.label);

describe('removals', () => {
	it('lists the mildest first and deleting last', () => {
		expect(labels([lib('shared', 'Kids'), lib('own', 'jack')], adult)).toEqual(['Remove from my library', 'Remove from Kids', 'Delete from CWA']);
	});
	it('keeps an adult from deleting what somebody else has', () => {
		const inside = [lib('own', 'jack'), lib('person', 'robin', false)];
		expect(labels(inside, adult)).toEqual(['Remove from my library']);
		expect(deleteBlockedBy(inside, adult)).toEqual(['robin']);
		expect(labels(inside, { ...adult, isAdmin: true })).toContain('Delete from CWA');
	});
	it('lets a child hide a shared book, and nothing more', () => {
		expect(labels([lib('shared', 'Kids', false)], child)).toEqual(['Hide for me']);
		expect(labels([lib('shared', 'Kids', false)], child, 1, true)).toEqual([]);
		expect(labels([lib('own', 'sam')], child)).toEqual(['Remove from my library']);
	});
	it('is only about deleting without libraries', () => {
		const alone = { ...adult, hasLibraries: false };
		expect(labels([], alone)).toEqual(['Delete book']);
		expect(labels([], alone, 3)).toEqual(['Delete books']);
		expect(labels([], { ...alone, canDelete: false })).toEqual([]);
	});
});

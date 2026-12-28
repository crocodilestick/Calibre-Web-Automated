import { expect, it } from 'vitest';
import { keepTyping } from './keep-typing';

it('keeps what was typed during the save and takes the rest from the server', () => {
	const sent = { title: 'Dune ', tags: ['a'], publisher: '' };
	const now = { title: 'Dune ', tags: ['a', 'b'], publisher: '' };
	const saved = { title: 'Dune', tags: ['a'], publisher: 'Ace' };
	expect(keepTyping(sent, now, saved)).toEqual({ title: 'Dune', tags: ['a', 'b'], publisher: 'Ace' });
});

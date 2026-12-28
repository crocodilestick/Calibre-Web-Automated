import { describe, expect, it } from 'vitest';
import { quoteText } from './highlight-text';

describe('quoteText', () => {
	it('joins the source line breaks inside a sentence', () => {
		expect(quoteText('see\nHolmes again, and to know how')).toBe('see Holmes again, and to know how');
		expect(quoteText('looking anxiously\n  about as it went')).toBe('looking anxiously about as it went');
	});

	it('keeps paragraph breaks after a sentence end', () => {
		expect(quoteText('“Seven!” I answered.\n“Indeed,” he said')).toBe('“Seven!” I answered.\n“Indeed,” he said');
		expect(quoteText('He wept.\n\nThen he slept.')).toBe('He wept.\n\nThen he slept.');
	});
});

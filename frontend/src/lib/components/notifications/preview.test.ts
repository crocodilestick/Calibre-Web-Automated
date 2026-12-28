import { describe, expect, it } from 'vitest';
import { fillText } from './preview';

describe('fillText', () => {
	it('fills in the fields the message has and leaves other braces alone', () => {
		expect(fillText('{title} for {person} {nope}', ['title'], { title: 'Emma', person: 'x' })).toBe('Emma for {person} {nope}');
	});
	it('drops a line whose fields are all empty, but keeps blank lines', () => {
		expect(fillText('Hi\n\n{title}\n{link}', ['title', 'link'], { title: 'Emma', link: '' })).toBe('Hi\n\nEmma');
	});
});

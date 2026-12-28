import { describe, expect, it } from 'vitest';
import { htmlText } from './html-text';

describe('htmlText', () => {
	it('drops tags and reads character codes', () => {
		expect(htmlText('<p>She is &#34;clever&#34;.</p><p>Everyone&#x27;s&nbsp;aunt &amp; more</p>')).toBe('She is "clever". Everyone\'s aunt & more');
	});
	it('leaves unknown names and impossible codes alone', () => {
		expect(htmlText('&foo; &#99999999;')).toBe('&foo; &#99999999;');
	});
});

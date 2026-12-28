/**
 * A highlight's text as a quote. Readest and the Kobo copy the line breaks in the book's
 * HTML source along with the words, so a highlight can break mid-sentence ("see⏎Holmes").
 * A line break with no sentence end before it becomes a space; one after a sentence end
 * stays, since KOReader keeps paragraph breaks that way.
 */
export function quoteText(text: string): string {
	return text.replace(/([^\s.!?:;"'”’)\]])[ \t]*\r?\n[ \t]*(?=\S)/g, '$1 ');
}

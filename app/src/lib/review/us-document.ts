import type { Country } from '#lib/settings/languages.js';

/** The codes that stand before a ZIP code, also for the districts and islands. */
const STATES =
	'AL|AK|AZ|AR|CA|CO|CT|DE|DC|FL|GA|HI|ID|IL|IN|IA|KS|KY|LA|ME|MD|MA|MI|MN|MS|MO|MT|NE|NV|NH|NJ|NM|NY|NC|ND|OH|OK|OR|PA|PR|RI|SC|SD|TN|TX|UT|VT|VA|WA|WV|WI|WY';

/** “MA 02116”, but not “DE 12345” before a German city: a word may only follow in a new line. */
const PLACE = new RegExp(`\\b(?:${STATES})\\s{1,2}\\d{5}(?:-\\d{4})?\\b(?![ \\t]*\\p{L})`, 'gu');
/** “$1,234.56”; European notation and other dollars (“A$”) do not count. */
const AMOUNT = /(?<![\p{L}\d])\$ ?\d{1,3}(?:,\d{3})*(?:\.\d{2})?(?![\d,.]*\d)/gu;

const count = (text: string, sign: RegExp) => new Set(text.match(sign)).size;

/**
 * Signs of a US document while the US is switched off: its account and case numbers would
 * only be questions. One sign alone also occurs in other documents, such as an invoice
 * from a US company.
 */
export function suggestsUs(text: string, countries: readonly Country[] | undefined): boolean {
	if (!countries || countries.includes('US')) return false;
	const places = count(text, PLACE);
	return places > 0 && places + count(text, AMOUNT) >= 3;
}

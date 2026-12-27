import { describe, expect, it } from 'vitest';
import { suggestsUs } from './us-document.js';

const STATEMENT = 'Jane Sample\n12 Main St\nBoston, MA 02116\nOpening $1,250.00\nCoffee $4.50\n';

describe('Hint for US documents', () => {
	it('appears for a place with a ZIP code and dollar amounts', () => {
		expect(suggestsUs(STATEMENT, ['DE', 'AT'])).toBe(true);
	});

	it('does not appear if the US is switched on or the settings are unknown', () => {
		expect(suggestsUs(STATEMENT, ['DE', 'AT', 'US'])).toBe(false);
		expect(suggestsUs(STATEMENT, undefined)).toBe(false);
	});

	it.each([
		'Miete $1.250,00 und $900,00 und $12,00',
		'Budget $100, $200, $300 und $400',
		'DE 10115 Berlin, DE 80331 München, Preis $5.00, $6.00',
		'Rechnung von Sample Inc., Boston, MA 02116, Betrag 90,00 EUR'
	])('does not appear for %s', (text) => {
		expect(suggestsUs(text, ['DE', 'AT'])).toBe(false);
	});
});

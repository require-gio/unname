import { describe, expect, it } from 'vitest';
import { translate, type MessageKey, type Values } from '#lib/i18n/translate.js';
import { questionTitle } from './question-title.js';

const de = (key: MessageKey, values?: Values) => translate('de', key, values);
const en = (key: MessageKey, values?: Values) => translate('en', key, values);

describe('frageTitel', () => {
	it('does not call phone numbers "Name" (regression delivery note)', () => {
		expect(questionTitle(de, 'uncertain', 'PHONE_NUMBER', 'contact')).toBe('Telefonnummer prüfen');
		expect(questionTitle(en, 'uncertain', 'PHONE_NUMBER', 'contact')).toBe('Check phone');
	});

	it('follows the category otherwise', () => {
		expect(questionTitle(de, 'uncertain', 'DATE_TIME', 'dates')).toBe('Datum prüfen');
		expect(questionTitle(de, 'uncertain', 'BIRTH_DATE', 'names')).toBe('Geburtsdatum prüfen');
		expect(questionTitle(de, 'uncertain', 'DE_TAX_NUMBER', 'finance_ids')).toBe(
			'Kennnummer prüfen'
		);
		expect(questionTitle(de, 'suspicion', 'LOCATION', 'locations')).toBe('Möglicher Ort');
	});

	it('uses concise prompts for names', () => {
		expect(questionTitle(de, 'suspicion', 'PERSON', 'names')).toBe('Möglicher Name');
		expect(questionTitle(de, 'uncertain')).toBe('Name prüfen');
	});

	it('falls back to a neutral label for unknown category', () => {
		expect(questionTitle(de, 'uncertain', 'CUSTOM_THING', null)).toBe('Merkmal prüfen');
	});
});

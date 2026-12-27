import { describe, expect, it } from 'vitest';
import { de } from '#lib/i18n/de.js';
import { translate, type Translator } from '#lib/i18n/translate.js';
import { ablehnungsText, canRetry, missingOcr, rejectionText } from './rejection.js';

describe('Rejection reasons', () => {
	it('maps sidecar and shell codes to custom messages', () => {
		expect(ablehnungsText('unsupported_file_format')).toBe('rejection.format');
		expect(ablehnungsText('file_too_large')).toBe('rejection.tooLarge');
		expect(ablehnungsText('too_large')).toBe('rejection.tooLarge');
		expect(ablehnungsText('empty')).toBe('rejection.empty');
		expect(ablehnungsText('not_submitted')).toBe('rejection.notProvided');
		expect(ablehnungsText('storage_failed')).toBe('rejection.storage');
		expect(ablehnungsText('ocr_unavailable')).toBe('rejection.ocr');
	});

	it('detects when a scan failed due to missing OCR', () => {
		expect(missingOcr(['empty', null, 'ocr_unavailable'])).toBe(true);
		expect(missingOcr(['empty', undefined, 'extraction_failed'])).toBe(false);
		expect(missingOcr([])).toBe(false);
	});

	it('offers another try only if the file itself is not the reason', () => {
		for (const code of ['timeout', 'analysis_failed', 'extraction_failed', 'ocr_unavailable', null])
			expect(canRetry(code)).toBe(true);
		for (const code of ['damaged', 'password_protected', 'comments', 'empty'])
			expect(canRetry(code)).toBe(false);
	});

	it('names the next step after the reason', () => {
		const t: Translator = (key, values) => translate('de', key, values);
		expect(rejectionText('old_office_format', t)).toBe(
			'Dieses Office-Format wird nicht unterstützt. Speichern Sie Texte in Word als .docx und Tabellen in Excel als .xlsx.'
		);
		expect(rejectionText('timeout', t)).toBe('Die Erkennung ist fehlgeschlagen.');
	});

	it('falls back to a generic message for unknown codes, never the raw code', () => {
		expect(ablehnungsText('neu_im_sidecar')).toBe('rejection.otherwise');
		expect(ablehnungsText(null)).toBe('rejection.otherwise');
		expect(de[ablehnungsText(undefined)]).not.toMatch(/sidecar/i);
	});
});

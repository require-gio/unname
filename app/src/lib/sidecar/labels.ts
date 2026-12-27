import type { Translator } from '#lib/i18n/translate.js';
import type { HealthReport, OcrStatus, SidecarStatus } from './types.js';

/**
 * Technical info about the running service – only for the “Technology” section
 * and the diagnostic report. Otherwise the UI talks about the work, not its
 * implementation (`gate-hinweis.ts`).
 */
export function technicalInfo(status: SidecarStatus, t: Translator): string {
	switch (status.state) {
		case 'ready':
			if (status.transport === 'unix' || status.port === null) {
				return t('settings.technical.state.ready.socket', {
					version: status.version,
					pid: String(status.pid)
				});
			}
			return t('settings.technical.state.ready', {
				version: status.version,
				pid: String(status.pid),
				port: String(status.port)
			});
		case 'unreachable':
			return t(
				status.restarting ? 'settings.technical.state.restart' : 'settings.technical.state.failure',
				{
					reason: status.reason
				}
			);
		case 'starting':
			return t('settings.technical.state.starting');
		case 'stopped':
			return t('settings.technical.state.stopped');
	}
}

/** OCR engine, version and availability for the technical settings. */
export function ocr(ocr: OcrStatus | undefined, t: Translator): string {
	if (!ocr) return t('settings.technical.ocr.value');
	if (ocr.state === 'missing') {
		return t(
			ocr.missing
				? `settings.technical.ocr.missing.${ocr.missing}`
				: 'settings.technical.ocr.missing'
		);
	}
	if (ocr.engine === 'tesseract') {
		return ocr.version
			? t('settings.technical.ocr.tesseract', { version: ocr.version })
			: t('settings.technical.ocr.value');
	}
	const value = ocr.os_version
		? t('settings.technical.ocr.vision', {
				revision: String(ocr.revision ?? 3),
				os: ocr.os_version,
				build: ocr.os_build ?? '–'
			})
		: t('settings.technical.ocr.vision.short');
	return ocr.state === 'warming' ? `${value}, ${t('models.ocr.preparation')}` : value;
}

/**
 * Whether the smaller model finds the names. The sidecar chooses it on devices with little
 * memory, or if it cannot load the usual one.
 */
export function limitedDetection(engine: HealthReport['nlp_engine'] | undefined): boolean {
	const name = engine?.active ?? engine?.selected;
	return !!name && name !== 'gliner';
}

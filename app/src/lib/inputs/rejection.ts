import type { MessageKey, Translator } from '#lib/i18n/translate.js';

/**
 * Reason a file was rejected – for display on the desktop.
 *
 * The codes come from two sources: the sidecar (`RejectedFile.code` on submit,
 * `EntryFile.error_code` after reading) and the shell (`inputs.rs`: unreadable,
 * too large, not submitted, iCloud only). The sidecar's own message is never shown:
 * it is written to the log.
 */
const TEXTS: Record<string, MessageKey> = {
	format_not_allowed: 'rejection.format',
	unsupported_file_format: 'rejection.format',
	missing_file_extension: 'rejection.format',
	unsupported: 'rejection.format',
	file_too_large: 'rejection.tooLarge',
	too_large: 'rejection.tooLarge',
	empty: 'rejection.empty',
	unreadable: 'rejection.unreadable',
	invalid_file_size: 'rejection.unreadable',
	missing_filename: 'rejection.unreadable',
	extraction_failed: 'rejection.unreadable',
	damaged: 'rejection.damaged',
	password_protected: 'rejection.password',
	old_office_format: 'rejection.oldOffice',
	text_encoding: 'rejection.encoding',
	too_many_pages: 'rejection.tooManyPages',
	embedded_content: 'rejection.embedded',
	charts_and_pictures: 'rejection.chartsAndPictures',
	footnotes: 'rejection.footnotes',
	form_fields: 'rejection.formFields',
	tracked_changes: 'rejection.trackedChanges',
	comments: 'rejection.comments',
	text_boxes: 'rejection.textBoxes',
	ocr_unavailable: 'rejection.ocr',
	analysis_failed: 'rejection.analysis',
	timeout: 'rejection.analysis',
	cancelled: 'file.cancelled',
	not_submitted: 'rejection.notProvided',
	storage_failed: 'rejection.storage',
	cloud_not_downloaded: 'rejection.cloud'
};

/** What the user can do about it. Not every reason has a next step. */
const TIPS: Record<string, MessageKey> = {
	damaged: 'rejection.damaged.tip',
	password_protected: 'rejection.password.tip',
	old_office_format: 'rejection.oldOffice.tip',
	text_encoding: 'rejection.encoding.tip',
	too_many_pages: 'rejection.tooManyPages.tip',
	embedded_content: 'rejection.embedded.tip',
	charts_and_pictures: 'rejection.chartsAndPictures.tip',
	footnotes: 'rejection.footnotes.tip',
	form_fields: 'rejection.formFields.tip',
	tracked_changes: 'rejection.trackedChanges.tip',
	comments: 'rejection.comments.tip',
	text_boxes: 'rejection.textBoxes.tip'
};

/** Reasons that are in the file itself. Reading the same copy again fails again. */
const PERMANENT: ReadonlySet<string> = new Set([
	...Object.keys(TIPS),
	'unsupported',
	'empty',
	'too_large'
]);

/** Whether another try with the same copy of the file can work. */
export function canRetry(code: string | null | undefined): boolean {
	return !code || !PERMANENT.has(code);
}

export function rejectionTip(code: string | null | undefined): MessageKey | undefined {
	return code ? TIPS[code] : undefined;
}

/** The reason and the next step, if there is one. */
export function rejectionText(code: string | null | undefined, t: Translator): string {
	const tip = rejectionTip(code);
	return tip ? `${t(ablehnungsText(code))} ${t(tip)}` : t(ablehnungsText(code));
}

/** Whether any code indicates OCR was unavailable. */
export function missingOcr(codes: Iterable<string | null | undefined>): boolean {
	for (const code of codes) if (code === 'ocr_unavailable') return true;
	return false;
}

export function ablehnungsText(code: string | null | undefined): MessageKey {
	return (code && TEXTS[code]) || 'rejection.otherwise';
}

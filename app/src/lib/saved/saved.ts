import type { Locale, Translator } from '#lib/i18n/translate.js';
import type {
	Entry,
	EntryFile,
	FileOutput,
	MaskingSpec,
	SkippedFile
} from '#lib/sidecar/api.gen.js';
import type { Label } from '#lib/sidecar/result-policy.js';

/**
 * Board “4 · Saved”: shows what is visible after a save.
 * All numbers and labels come from the sidecar (`EntryFile.output`,
 * `Entry.exports`); this code only builds rows and sentences.
 *
 * Since the draft (AS3) a saved entry is a draft with exports:
 * each save appears in the export history, newest first.
 */

/** One save: method, folder and result for each file. */
export interface Saving {
	/** ID in the export history; `null` for legacy entries without history. */
	id: string | null;
	time: string | null;
	masking: MaskingSpec;
	folder: string | null;
	files: { id: string; name: string; output: FileOutput; path: string | null }[];
	/** Chosen files that are missing from this save, with the reason as a code. */
	notSaved: readonly SkippedFile[];
}

// A review with no masked copies still records the parent in its export
// metadata. Opening it would show the files from unrelated saves.
function outputFolder(
	directory: string | null | undefined,
	files?: readonly { output?: FileOutput | null }[] | null
): string | null {
	if (files?.length && files.every((file) => file.output?.status === 'unchanged')) return null;
	return directory ?? null;
}

/** All saves, newest first. Legacy entries have at most one. */
export function savings(entry: Entry): Saving[] {
	const history = entry.exports ?? [];
	if (history.length > 0) {
		return [...history].reverse().map((saving) => ({
			id: saving.id,
			time: saving.saved_at,
			masking: saving.masking,
			folder: outputFolder(saving.directory, saving.files),
			files: (saving.files ?? []).map((file) => ({
				id: file.file_id,
				name: file.name,
				output: file.output,
				path: file.path ?? null
			})),
			notSaved: saving.not_saved ?? []
		}));
	}
	const files = (entry.files ?? []).flatMap((file) =>
		file.output
			? [{ id: file.id, name: file.name, output: file.output, path: file.output_path ?? null }]
			: []
	);
	if (files.length === 0 && !entry.saved_at) return [];
	return [
		{
			id: null,
			time: entry.saved_at ?? null,
			masking: entry.masking,
			folder: outputFolder(entry.output_dir, files),
			files,
			notSaved: []
		}
	];
}

/** Read the latest folder without building every export's file list for history rows. */
export function lastFolder(entry: Pick<Entry, 'exports' | 'output_dir' | 'files'>): string | null {
	const last = entry.exports?.at(-1);
	return last
		? outputFolder(last.directory, last.files)
		: outputFolder(entry.output_dir, entry.files);
}

/**
 * Whether a reply can be translated back, for history rows: one reversible
 * file in any save is enough. Without labels the chosen method decides.
 * Reads only what it needs, so an incomplete old entry cannot break the list.
 */
export function canRestore(entry: Pick<Entry, 'exports' | 'files' | 'masking'>): boolean {
	const saves = entry.exports?.length ? entry.exports : [{ files: entry.files ?? [] }];
	const labels = saves.map((save) =>
		(save.files ?? []).flatMap((file) =>
			file.output?.status === 'saved' && file.output.label ? [file.output.label] : []
		)
	);
	if (labels.some((save) => save.includes('reversible'))) return true;
	const masking = entry.exports?.at(-1)?.masking ?? entry.masking;
	return labels.at(-1)?.length === 0 && masking.method === 'reversible';
}

/** The most recent save – or an empty placeholder if nothing is saved yet. */
export function lastSaving(entry: Entry): Saving {
	return (
		savings(entry)[0] ?? {
			id: null,
			time: null,
			masking: entry.masking,
			folder: entry.output_dir ?? null,
			files: [],
			notSaved: []
		}
	);
}

type Source = Entry | Saving;

function asSaving(source: Source): Saving {
	return 'kind' in source ? lastSaving(source) : source;
}

/**
 * “Since the save changed”: the sidecar counts any change to
 * masking, decisions, files, or detection; viewing only does not.
 */
export function sinceTheSaveChanged(
	entry: Pick<Entry, 'draft_revision' | 'saved_revision'>
): boolean {
	const saved = entry.saved_revision;
	return saved !== null && saved !== undefined ? (entry.draft_revision ?? 0) > saved : false;
}

type SidecarLabel = 'reversible' | 'irreversible' | 'anonymous';

/**
 * Translate the sidecar label into the UI language.
 * The sidecar assigns the label (`#lib/sidecar/result-policy.ts`); this function
 * only translates, never decides.
 */
export function labelFrom(label: SidecarLabel): Label {
	if (label === 'anonymous') return 'anonymous';
	return label === 'reversible' ? 'reversible' : 'irreversible';
}

export interface SavedLine {
	id: string;
	/** File number starting at 1 for “View” (`?datei=n`). */
	number: number;
	/** Name of the protected copy, otherwise the original name. */
	name: string;
	/** How the copy differs from the original file. */
	notices: string[];
	/** Who decided about the masked places. */
	decisions: string[];
	pages: number | null;
	canAccess: boolean;
	masked: number;
	label: Label | null;
	inventedNames: boolean;
	/** No masking needed: no copy created. */
	unchanged: boolean;
}

/**
 * Saved files in entry order. `number` refers to the file in review;
 * a removed file has 0.
 */
export function savedLines(
	source: Source,
	t: Translator,
	entry?: Pick<Entry, 'files'>
): SavedLine[] {
	const saving = asSaving(source);
	const order = ('kind' in source ? source : entry)?.files ?? [];
	const numbers = new Map(order.map((file, index) => [file.id, index + 1]));
	return saving.files.map((file): SavedLine => {
		const { output, path } = file;
		const number = numbers.get(file.id) ?? 0;
		const unchanged = output.status === 'unchanged';
		// The shell may have numbered the file to avoid overwriting an earlier save.
		const name = unchanged ? file.name : path?.split(/[\\/]/).at(-1) || output.name || file.name;
		const pages = output.rendered_pages || (number ? order[number - 1].pages : null);
		return {
			id: file.id,
			number,
			name,
			pages: /\.(pdf|docx|xlsx)$/i.test(name) && pages ? pages : null,
			masked: output.masked ?? 0,
			notices: unchanged ? [] : outputNotices(output, t),
			decisions: decisions(output, t),
			canAccess:
				!unchanged &&
				!!(saving.folder && path && output.name && output.sha256 && output.size_bytes != null),
			label: !unchanged && output.label ? labelFrom(output.label) : null,
			inventedNames: !unchanged && !!output.contains_surrogates,
			unchanged
		};
	});
}

/**
 * How the copy differs from the original file: a scan PDF with a text layer,
 * pages that became pictures, or a plain text file if OCR could not read an embedded
 * code or the original format could not be edited.
 * Used for “Saved” and the review report.
 */
export function outputNotices(output: FileOutput, t: Translator): string[] {
	const parts: string[] = [];
	if (output.readback_failed) parts.push(t('saved.fallback'));
	else if (output.saved_as_text) parts.push(t('saved.asText'));
	else if (output.from_scan) parts.push(t('saved.fromImage'));
	if (output.redacted_areas) parts.push(t('saved.redactions', { n: output.redacted_areas }));
	if (output.open_pictures) parts.push(t('saved.openPictures', { n: output.open_pictures }));
	if (output.removed_pictures) {
		const workbook = /\.xlsx$/i.test(output.name ?? '');
		parts.push(
			t(workbook ? 'saved.removedPictures.workbook' : 'saved.removedPictures', {
				n: output.removed_pictures
			})
		);
	}
	if (output.scan_text_layer) parts.push(t('saved.scanTextLayer'));
	if (output.picture_pages) parts.push(t('saved.picturePages', { n: output.picture_pages }));
	if (output.blackened_codes) parts.push(t('saved.blackenedCodes', { n: output.blackened_codes }));
	return parts;
}

/** How many files this save wrote as protected copies to the target folder. */
export function savedNum(source: Source): number {
	return asSaving(source).files.filter((file) => file.output.status === 'saved').length;
}

/**
 * "2 of 4": how many files of the latest save are there, if some are missing.
 * Files without anything to mask count as done.
 */
export function partlySaved(
	entry: Pick<Entry, 'exports'>
): { n: number; total: number } | undefined {
	const last = entry.exports?.at(-1);
	const missing = last?.not_saved?.length ?? 0;
	if (!missing) return undefined;
	const n = last?.files?.length ?? 0;
	return { n, total: n + missing };
}

/** Decisions about one file by origin; zero counts are left out. */
function decisions(output: FileOutput, t: Translator): string[] {
	const parts: string[] = [];
	if (output.decided_by_user) parts.push(t('saved.byYou', { n: output.decided_by_user }));
	if (output.decided_by_ai) parts.push(t('saved.byAi', { n: output.decided_by_ai }));
	if (output.masked_without_decision) {
		parts.push(t('saved.inDoubt', { n: output.masked_without_decision }));
	}
	return parts;
}

export interface Fact {
	label: string;
	values: string[];
}

/**
 * What the details of a saved file show; a fact without a value is left out. A file that
 * needed no copy has none: its row already says so.
 */
export function lineFacts(line: SavedLine, t: Translator): Fact[] {
	if (line.unchanged) return [];
	const extent = /\.xlsx$/i.test(line.name) ? 'saved.sheets' : 'saved.pages';
	const facts: Fact[] = [
		{ label: t('saved.fact.extent'), values: line.pages ? [t(extent, { n: line.pages })] : [] },
		{ label: t('saved.fact.masked'), values: [t('saved.places', { n: line.masked })] },
		{ label: t('saved.fact.decisions'), values: line.decisions },
		{ label: t('saved.fact.notices'), values: line.notices }
	];
	return facts.filter((fact) => fact.values.length > 0);
}

function labelsBy(saving: Saving): SidecarLabel[] {
	return saving.files.flatMap((file) =>
		file.output.status === 'saved' && file.output.label ? [file.output.label] : []
	);
}

export type ReturnPath = 'restore' | 'irreversible' | 'level3';

/**
 * Determines which card appears in the list: use restore only when something can be
 * restored; use the strongest level only when every saved file carries it.
 * (`level3` instead of the label itself: the word stem must not appear in any Svelte file,
 * `result-policy.spec.ts`.)
 *
 * Export history counts every save: if an earlier save was reversible, its mappings stay in the
 * table and restore can continue.
 */
export function returnPath(entry: Entry): ReturnPath {
	if (canRestore(entry)) return 'restore';
	const labels = labelsBy(lastSaving(entry));
	return labels.length > 0 && labels.every((label) => label === 'anonymous')
		? 'level3'
		: 'irreversible';
}

/**
 * The label that the view already states for the whole save: in the card below the files,
 * or through the method in the footer. A file repeats its label only if it differs.
 */
export function statedLabel(way: ReturnPath, masking: MaskingSpec): Label {
	if (way === 'level3') return 'anonymous';
	return way === 'irreversible' ? 'irreversible' : labelFrom(masking.method);
}

/** Time of a save or a copy; `day` is null for today. */
export function savedMoment(
	time: string | null | undefined,
	language: Locale
): { day: string | null; time: string } | null {
	const date = new Date(time ?? NaN);
	if (!Number.isFinite(date.valueOf())) return null;
	const locale = language === 'de' ? 'de-AT' : 'en-GB';
	const today = date.toDateString() === new Date().toDateString();
	return {
		day: today
			? null
			: date.toLocaleDateString(locale, { day: 'numeric', month: 'short', year: 'numeric' }),
		time: date.toLocaleTimeString(locale, { hour: '2-digit', minute: '2-digit' })
	};
}

/**
 * Show up to three path components, omitting the bundle identifier for
 * managed exports. The full path stays available in the tooltip.
 */
export function folderShort(path: string): string {
	const parts = path.split(/[\\/]+/).filter((part) => part !== '' && !/^[A-Za-z]:$/.test(part));
	const managed = parts.at(-3) === 'org.unname.desktop' && parts.at(-2) === 'Exports';
	return parts.slice(managed ? -2 : -3).join(' › ') || path;
}

/**
 * Files whose job data have expired – only archive without a draft (E9).
 * Since the draft (AS1) no new file expires.
 */
export function expired(files: readonly Pick<EntryFile, 'id' | 'name' | 'status'>[]) {
	return files
		.filter((file) => file.status === 'expired')
		.map((file) => ({ id: file.id, name: file.name }));
}

/**
 * Files that need their original again: archive (E9) and files whose saved copy is
 * no longer readable (`unavailable`).
 */
export function needingOriginal(files: readonly Pick<EntryFile, 'id' | 'name' | 'status'>[]) {
	return files
		.filter((file) => file.status === 'expired' || file.status === 'unavailable')
		.map((file) => ({ id: file.id, name: file.name }));
}

/** Name under which the review report is suggested. */
export function reportFileName(entry: Pick<Entry, 'title'>, t: Translator): string {
	const title = [...entry.title]
		.map((character) =>
			character.charCodeAt(0) < 32 || '\\/:*?"<>|'.includes(character) ? ' ' : character
		)
		.join('')
		.replace(/ +/g, ' ')
		.trim();
	return `${t('report.file', { title: title || t('report.title') })}.txt`;
}

/** Describe the method used for each save in the export history. */
export function methodText(masking: MaskingSpec, t: Translator): string {
	if (masking.anonymize) return t('masking.all');
	const method = t(masking.method === 'reversible' ? 'masking.reversible' : 'masking.irreversible');
	return `${method} (${t(`masking.style.${masking.style}`)})`;
}

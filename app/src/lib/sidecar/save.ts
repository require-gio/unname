import { invoke } from '@tauri-apps/api/core';
import type { Entry, SaveEntryRequest } from './api.gen.js';

/**
 * Save via the shell.
 *
 * The shell checks each staged file and publishes the batch in its own
 * folder under the day's exports or a user-selected parent.
 */

/** Error reported by the shell on failed save. */
export interface StorageError {
	/**
	 * From sidecar: `irreversible_confirmation_required`, `files_expired`,
	 * `still_processing`, `export_failed`, `nothing_to_save` …
	 * From the shell: `not_ready`, `target`, `publish`, `staging`, `save_failed`.
	 */
	code: string;
	message: string;
	file_id: string | null;
}

export interface SavedFile {
	file_id: string;
	path: string;
	name: string;
}

export interface StorageResult {
	entry: Entry;
	directory: string;
	files: SavedFile[];
	/** Files without masked locations; no copy is created. */
	unchanged: string[];
	committed_mappings: number;
	/** The target folder is synchronized (iCloud Drive, File Provider). */
	cloud: boolean;
}

export function istStorageError(value: unknown): value is StorageError {
	return (
		typeof value === 'object' &&
		value !== null &&
		typeof (value as { code?: unknown }).code === 'string'
	);
}

/**
 * "Save all n files". `null` means the folder dialog was cancelled.
 * Errors are returned as `StorageError`.
 */
export function saveEntry(
	entryId: string,
	request: SaveEntryRequest,
	options: {
		select: boolean;
		dialogTitle: string;
		tag: string;
		/** Folder of last save: only the initial location for the dialog. */
		lastFolder?: string | null;
	}
): Promise<StorageResult | null> {
	return invoke<StorageResult | null>('save_entry', {
		entryId: entryId,
		request: request,
		choose: options.select,
		dialogTitle: options.dialogTitle,
		tag: options.tag,
		lastDirectory: options.lastFolder ?? null
	});
}

export interface Reimported {
	entry: Entry | null;
	replaced: { file_id: string; new_id: string; changed: boolean }[];
	/** Originals that were unknown and not selected in the dialog. */
	missing: string[];
	failed: string[];
}

/** "Select original": reload legacy files and unreadable copies. */
export function reimportOriginals(
	entryId: string,
	files: { id: string; name: string }[],
	title: string
): Promise<Reimported> {
	return invoke<Reimported>('reload_entry_files', {
		entryId: entryId,
		files: files,
		title: title
	});
}

/** Save the review report to a location chosen in the dialog; `null` = cancelled. */
export function saveTextFile(title: string, name: string, content: string): Promise<string | null> {
	return invoke<string | null>('save_text_file', { title: title, name, content: content });
}

/** Open the target folder in the file manager. */
export function openFolder(path: string): Promise<void> {
	return invoke<void>('reveal_export', { path: path });
}

/** Only IDs cross this boundary. The shell checks the published copy against the export. */
export function openMaskedFile(
	entryId: string,
	exportId: string | null,
	fileId: string
): Promise<void> {
	return invoke('open_saved_file', { entryId, exportId, fileId });
}

/** Copies the text of a masked copy in reading order. It does not pass the webview. */
export function copyMaskedText(
	entryId: string,
	exportId: string | null,
	fileId: string
): Promise<void> {
	return invoke('copy_saved_text', { entryId, exportId, fileId });
}

/** A null file ID selects all masked copies. Returns the actual, collision-free name. */
export function downloadMaskedFiles(
	entryId: string,
	exportId: string | null,
	fileId: string | null,
	tag: string
): Promise<string> {
	return invoke('download_saved_files', { entryId, exportId, fileId, tag });
}

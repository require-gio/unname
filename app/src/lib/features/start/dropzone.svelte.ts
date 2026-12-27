import { isTauri } from '@tauri-apps/api/core';
import { goto } from '$app/navigation';
import { resolve } from '$app/paths';
import { createEntry, deleteEntry } from '#lib/sidecar/api-v2.js';
import type { Entry, RejectedFile } from '#lib/sidecar/api.gen.js';
import {
	listenDropzone,
	submitSelection,
	selectFiles,
	type Selection
} from '#lib/sidecar/inputs.js';
import { gateNotice } from '#lib/sidecar/gate-notice.js';
import { sidecarGate } from '#lib/sidecar/gate.svelte.js';
import { fetchGeoeffnete } from '#lib/sidecar/system.js';
import type { SidecarConnection } from '#lib/sidecar/types.js';
import { t } from '#lib/state/i18n.svelte.js';
import { start } from '#lib/state/start.svelte.js';
import { history } from '#lib/state/history.svelte.js';
import { spaceReview } from '#lib/history/disk-space.js';

export interface DropzoneMessage {
	text: string;
	rejected: RejectedFile[];
}

/**
 * Drop files or a folder on the start page via dialog or by dragging onto the window.
 *
 * Process: create an entry with start-page masking, submit the selection through the shell,
 * then navigate to the entry. If no file is accepted, delete the empty entry so the history
 * stays clean.
 *
 * While processing is still starting, do not block; just note the pending selections.
 * The shell holds a selection briefly and will submit it once ready. This avoids a
 * double wait for users who drop files immediately after opening.
 */
export class Dropzone {
	/** Something is being dragged over the window. */
	zieht = $state(false);
	busy = $state(false);
	message = $state<DropzoneMessage | null>(null);
	/**
	 * Selections that arrived while processing was still starting or while another one was
	 * being handed over. macOS reports documents of different kinds that are opened together
	 * one kind after the other, so a second selection follows within moments.
	 */
	queued = $state<Selection[]>([]);

	/** Temporary block while processing is starting. */
	get starts(): boolean {
		if (sidecarGate.mayUpload) return false;
		const notice = gateNotice({
			snapshot: sidecarGate.snapshot,
			outside: sidecarGate.outside
		});
		return notice?.position === 'starts';
	}

	async select(folder: boolean): Promise<void> {
		if (this.busy || (!sidecarGate.mayUpload && !this.starts)) return;
		this.message = null;
		let selection: Selection | null;
		try {
			selection = await selectFiles(
				folder,
				t(folder ? 'dropzone.dialog.folder' : 'dropzone.dialog.files'),
				t('dropzone.dialog.filter')
			);
		} catch {
			this.message = { text: t('dropzone.error'), rejected: [] };
			return;
		}
		if (selection) await this.accept(selection);
	}

	async accept(selection: Selection): Promise<void> {
		if (this.busy) {
			// The shell has handed the selection out; without this its files would be lost.
			if (selection.names.length > 0) this.queued.push(selection);
			return;
		}
		const connection = sidecarGate.connection;
		if (!connection || !sidecarGate.mayUpload) {
			// Blocked: the drop area already shows the reason; a drop during the block
			// is ignored by the shell. Only the start can be waited for.
			if (this.starts && selection.names.length > 0) {
				this.message = null;
				this.queued.push(selection);
			}
			return;
		}
		this.message = null;
		if (selection.names.length === 0) {
			this.message = { text: t('dropzone.noFiles'), rejected: [] };
			return;
		}

		this.busy = true;
		void spaceReview(connection, t);
		let entry: Entry | null = null;
		try {
			// No saved default in the window yet (drop right after start):
			// the sidecar provides its default instead of inheriting the initial
			// reversible state.
			entry = await createEntry(connection, {
				kind: 'documents',
				masking: start.presetLoaded ? start.masking.asRequest() : null
			});
			let accepted = 0;
			let skipped = 0;
			let shortened = false;
			const rejected: RejectedFile[] = [];
			// What arrives in the meantime belongs to the same entry.
			for (let next: Selection | undefined = selection; next; next = this.queued.shift()) {
				const result = await submitSelection(entry.id, next.id);
				accepted += result.accepted.length;
				rejected.push(...result.rejected);
				skipped += next.skipped;
				shortened ||= next.truncated;
			}
			if (accepted === 0) {
				await discard(connection, entry.id);
				this.message = {
					text: t('dropzone.allRejected', { n: rejected.length }),
					rejected
				};
				return;
			}
			void history.update();
			await goto(resolve('/(app)/entry/[id]', { id: entry.id }), {
				state: { inputs: { rejected, skipped, shortened } }
			});
		} catch {
			if (entry) await discard(connection, entry.id);
			this.message = { text: t('dropzone.error'), rejected: [] };
		} finally {
			this.busy = false;
		}
		// Came while the entry was already opening: it gets an entry of its own.
		const late = this.queued.shift();
		if (late) await this.accept(late);
	}

	/**
	 * Submit the pending selections once the gate releases. If the start fails or
	 * resets, discard them with a message; otherwise a stale promise would remain.
	 *
	 * Reads the gate state; called from a `$effect`.
	 */
	nachholen(): void {
		if (this.busy || this.queued.length === 0) return;
		if (sidecarGate.mayUpload && sidecarGate.connection) {
			const selection = this.queued.shift();
			if (selection) void this.accept(selection);
		} else if (!this.starts) {
			this.queued = [];
			this.message = { text: t('dropzone.queued.expire'), rejected: [] };
		}
	}

	/**
	 * Complete whatever the menu bar or dock requested (`start.angefordert`).
	 * Reads the state; called from a `$effect`.
	 */
	completeRequest(): void {
		const request = start.angefordert;
		if (!request) return;
		start.angefordert = null;
		if (request === 'opened') void this.acceptGeoeffnete();
		else void this.select(request === 'folder');
	}

	/**
	 * Documents from dock or “Open with”: same path as a drop onto the window.
	 * On cold start they arrive before any listener; the start page therefore also
	 * fetches them once on open.
	 */
	async acceptGeoeffnete(): Promise<void> {
		let selection: Selection | null;
		try {
			selection = await fetchGeoeffnete();
		} catch {
			this.message = { text: t('dropzone.error'), rejected: [] };
			return;
		}
		if (!selection) return;
		start.kind = 'documents';
		await this.accept(selection);
	}

	/** Stop listening for drops over the window and clean up. */
	listen(): () => void {
		if (!isTauri()) return () => {};
		const abmelden = listenDropzone({
			ziehen: (active) => (this.zieht = active),
			abgelegt: (selection) => {
				// Dropping files means documents — also from text mode.
				start.kind = 'documents';
				void this.accept(selection);
			}
		});
		return () => void abmelden.then((ab) => ab());
	}
}

async function discard(connection: SidecarConnection, id: string): Promise<void> {
	try {
		await deleteEntry(connection, id);
	} catch {
		// If it remains, the history retention period will remove it.
	}
}

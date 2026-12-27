import { entryRestore } from '#lib/history/entry-meta.js';
import type { CopiedText, Entry } from '#lib/sidecar/api.gen.js';
import { outputSegments } from '#lib/text-mode/output.js';
import type { Segment } from '#lib/ui/segments.js';
import type { ReturnPath } from './saved.js';

/**
 * A copied text in the history: the same view as for saved documents, with the text itself
 * in place of the files. The sidecar keeps both versions encrypted with the entry.
 */

export type Version = 'masked' | 'original';

/** Both versions with the replaced places marked at the same spots. */
export function copiedSegments(copy: CopiedText, version: Version): Segment[] {
	const places = copy.applied_findings ?? [];
	if (version === 'masked') {
		return outputSegments({ text: copy.text, applied_findings: places }, copy.original);
	}
	const segments: Segment[] = [];
	let cursor = 0;
	for (const place of [...places].sort((a, b) => a.original_start - b.original_start)) {
		const { original_start: start, original_end: end } = place;
		if (start < cursor || end <= start || end > copy.original.length) continue;
		if (start > cursor) segments.push({ kind: 'plain', text: copy.original.slice(cursor, start) });
		segments.push({
			kind: 'masked-original',
			text: copy.original.slice(start, end),
			id: place.finding_id,
			type: place.entity_type
		});
		cursor = end;
	}
	if (cursor < copy.original.length)
		segments.push({ kind: 'plain', text: copy.original.slice(cursor) });
	return segments;
}

/**
 * Whether a reply can be translated back, or why not. `null` if the entry has no text or
 * nothing in it was masked: then there is nothing to say about the masking.
 */
export function copiedPath(entry: Entry, copy: CopiedText | null): ReturnPath | null {
	if (entryRestore(entry) === 'restore') return 'restore';
	if (!copy?.applied_findings?.length) return null;
	return copy.label === 'anonymous' ? 'level3' : 'irreversible';
}

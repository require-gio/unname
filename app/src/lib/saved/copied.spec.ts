import { describe, expect, it } from 'vitest';
import type { CopiedText, Entry } from '#lib/sidecar/api.gen.js';
import { segmentText } from '#lib/ui/segments.js';
import { copiedPath, copiedSegments } from './copied.js';

const original = 'Hallo 😀 Hans Meier, bitte Petra Novak anrufen.';
const text = 'Hallo 😀 <<PERSON_1>>, bitte  anrufen.';

function place(id: string, value: string, output: string, mode = 'token_deterministic') {
	const start = original.indexOf(value);
	const outputStart = output ? text.indexOf(output) : text.indexOf(' anrufen');
	return {
		finding_id: id,
		entity_type: 'PERSON',
		mode,
		original_start: start,
		original_end: start + value.length,
		output_start: outputStart,
		output_end: outputStart + output.length
	};
}

const copy: CopiedText = {
	original,
	text,
	applied_findings: [
		place('b', 'Petra Novak', '', 'remove'),
		place('a', 'Hans Meier', '<<PERSON_1>>')
	],
	label: 'reversible'
};

const entry = (method: 'reversible' | 'irreversible') =>
	({ kind: 'text', status: 'copied', masking: { method } }) as Entry;

describe('Copied text', () => {
	it('marks the same places in both versions and keeps the text complete', () => {
		const masked = copiedSegments(copy, 'masked');
		expect(segmentText(masked)).toBe(text);
		expect(masked.filter((s) => s.kind !== 'plain').map((s) => s.text)).toEqual(['<<PERSON_1>>']);

		const plain = copiedSegments(copy, 'original');
		expect(segmentText(plain)).toBe(original);
		expect(plain.filter((s) => s.kind !== 'plain').map((s) => [s.id, s.text])).toEqual([
			['a', 'Hans Meier'],
			['b', 'Petra Novak']
		]);
	});

	it('leaves a place unmarked that does not fit the text', () => {
		const broken = { ...place('a', 'Hans Meier', '<<PERSON_1>>'), original_end: 4000 };
		const plain = copiedSegments({ ...copy, applied_findings: [broken] }, 'original');
		expect(plain).toEqual([{ kind: 'plain', text: original }]);
	});

	it('offers the way back or says why there is none', () => {
		expect(copiedPath(entry('reversible'), copy)).toBe('restore');
		// The codes are in the table even if the entry has no text.
		expect(copiedPath(entry('reversible'), null)).toBe('restore');
		const permanent = { ...copy, label: 'irreversible' as const };
		expect(copiedPath(entry('irreversible'), permanent)).toBe('irreversible');
		expect(copiedPath(entry('irreversible'), { ...copy, label: 'anonymous' })).toBe('level3');
		expect(copiedPath(entry('irreversible'), null)).toBeNull();
		expect(copiedPath(entry('irreversible'), { ...permanent, applied_findings: [] })).toBeNull();
	});
});

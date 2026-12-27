import { describe, expect, it } from 'vitest';
import { translate } from '#lib/i18n/translate.js';
import type { Entry, EntryFile, EntryReportResponse, FileOutput } from '#lib/sidecar/api.gen.js';
import { entryReport, entryReportAsText } from '#lib/export/entry-report.js';
import {
	expired,
	needingOriginal,
	outputNotices,
	reportFileName,
	labelFrom,
	lineFacts,
	savedMoment,
	savedNum,
	savedLines,
	lastFolder,
	lastSaving,
	methodText,
	partlySaved,
	folderShort,
	returnPath,
	sinceTheSaveChanged,
	savings,
	statedLabel
} from './saved.js';

const t = (key: Parameters<typeof translate>[1], values?: Record<string, string | number>) =>
	translate('de', key, values);

function output(part: Partial<FileOutput> = {}): FileOutput {
	return {
		status: 'saved',
		name: 'Rechnung_geschützt.pdf',
		format: 'pdf',
		label: 'reversible',
		masked: 13,
		decided_by_user: 2,
		decided_by_ai: 0,
		masked_without_decision: 1,
		...part
	};
}

function file(id: string, name: string, output: FileOutput | null, part: Partial<EntryFile> = {}) {
	return { id, name, format: 'pdf', size_bytes: 1, status: 'review', output, ...part } as EntryFile;
}

function entry(files: EntryFile[], method: 'reversible' | 'irreversible' = 'reversible') {
	return {
		id: 'e-1',
		title: 'Rechnung & Angebot',
		kind: 'documents',
		status: 'saved',
		created_at: '2026-10-23T09:00:00Z',
		updated_at: '2026-10-23T09:00:00Z',
		masking: {
			method: method,
			style: method === 'reversible' ? 'codes' : 'placeholder',
			categories: ['finance_ids', 'names'],
			anonymize: false
		},
		files: files,
		output_dir: '/Users/giorgi/Dokumente/Kunden/geschützt'
	} as Entry;
}

describe('Saved view', () => {
	const saved = entry([
		file('j-1', 'Rechnung.pdf', output()),
		file(
			'j-2',
			'Vollmacht_Scan.jpg',
			output({
				name: 'Vollmacht_Scan_geschützt.txt',
				format: 'txt',
				from_scan: true,
				readback_failed: true,
				masked: 6,
				decided_by_user: 0,
				decided_by_ai: 1,
				masked_without_decision: 0,
				contains_surrogates: true
			})
		),
		file(
			'j-3',
			'Notiz.txt',
			output({
				status: 'unchanged',
				name: null,
				label: null,
				masked: 0,
				decided_by_user: 0,
				masked_without_decision: 0
			})
		)
	]);

	it('shows protected copies with label and the file without a copy', () => {
		const lines = savedLines(saved, t);
		expect(
			lines.map((line) => [line.name, line.masked, line.unchanged, line.label, line.number])
		).toEqual([
			['Rechnung_geschützt.pdf', 13, false, 'reversible', 1],
			['Vollmacht_Scan_geschützt.txt', 6, false, 'reversible', 2],
			['Notiz.txt', 0, true, null, 3]
		]);
		expect(lines[1].inventedNames).toBe(true);
		expect(savedNum(saved)).toBe(2);
	});

	it('only enables masked outputs with a recorded path and verification data', () => {
		const checked = output({ sha256: 'b'.repeat(64), size_bytes: 42 });
		const path = { output_path: 'C:\\Exports\\Rechnung_geschützt (3).pdf', pages: 2 };
		const lines = savedLines(
			entry([
				file('a', 'Rechnung.pdf', checked, path),
				file('b', 'Rechnung.pdf', checked),
				file('c', 'Rechnung.pdf', output(), path),
				file('d', 'Notiz.txt', { ...checked, status: 'unchanged' }, path)
			]),
			t
		);
		expect(lines.map((line) => line.canAccess)).toEqual([true, false, false, false]);
		expect(lines[0]).toMatchObject({ name: 'Rechnung_geschützt (3).pdf', pages: 2 });
		expect(lines[3]).toMatchObject({ name: 'Notiz.txt', label: null });
	});

	it('lists the details of a file as labeled facts and leaves out empty ones', () => {
		const facts = (part: Partial<FileOutput>, pages: number | null = null) =>
			lineFacts(savedLines(entry([file('j-1', 'a.pdf', output(part), { pages })]), t)[0], t).map(
				(fact) => [fact.label, ...fact.values]
			);
		expect(facts({ decided_by_ai: 1, redacted_areas: 1, open_pictures: 2 }, 2)).toEqual([
			['Umfang', '2 Seiten'],
			['Maskiert', '13 Stellen'],
			[
				'Entscheidungen',
				'2 von Ihnen entschieden',
				'eine von der lokalen KI geklärt',
				'eine im Zweifel maskiert'
			],
			['Hinweise', 'ein Bereich dauerhaft geschwärzt', '2 Bilder nicht geprüft']
		]);
		expect(facts({ decided_by_user: 0, masked_without_decision: 0 })).toEqual([
			['Maskiert', '13 Stellen']
		]);
		// Its row says that no copy was needed, whatever was decided about it.
		expect(facts({ status: 'unchanged', masked: 0 }, 2)).toEqual([]);
	});

	it('counts sheets instead of pages in a workbook', () => {
		const workbook = file('j-1', 'k.xlsx', output({ name: 'k_geschützt.xlsx' }), { pages: 1 });
		expect(lineFacts(savedLines(entry([workbook]), t)[0], t)[0].values).toEqual(['1 Blatt']);
	});

	it('knows which label the view already states for all files', () => {
		const masking = (method: 'reversible' | 'irreversible') => entry([], method).masking;
		expect(statedLabel('irreversible', masking('irreversible'))).toBe('irreversible');
		// Nothing in a reversible save became a code: the card says so.
		expect(statedLabel('irreversible', masking('reversible'))).toBe('irreversible');
		expect(statedLabel('level3', masking('irreversible'))).toBe('anonymous');
		// An earlier save can be restored, the last one cannot.
		expect(statedLabel('restore', masking('irreversible'))).toBe('irreversible');
		expect(statedLabel('restore', masking('reversible'))).toBe('reversible');
	});

	it('leaves out the day of today', () => {
		expect(savedMoment(new Date().toISOString(), 'de')?.day).toBeNull();
		expect(savedMoment('2020-02-03T10:00:00Z', 'de')?.day).toBe('3. Feb. 2020');
		expect(savedMoment(null, 'de')).toBeNull();
		expect(savedMoment('unknown', 'de')).toBeNull();
	});

	it('shows restore only when something can be restored', () => {
		expect(returnPath(saved)).toBe('restore');
		const irreversible = (label: FileOutput['label']) =>
			entry([file('j-1', 'a.pdf', output({ label }))], 'irreversible');
		expect(returnPath(irreversible('irreversible'))).toBe('irreversible');
		expect(returnPath(irreversible('anonymous'))).toBe('level3');
		// only the highest level if every saved file supports it.
		expect(
			returnPath(
				entry(
					[
						file('j-1', 'a.pdf', output({ label: 'anonymous' })),
						file('j-2', 'b.pdf', output({ label: 'irreversible' }))
					],
					'irreversible'
				)
			)
		).toBe('irreversible');
		expect(labelFrom('anonymous')).toBe('anonymous');
	});

	it('shortens the target folder and suggests a report name without path separators', () => {
		expect(folderShort('/Users/giorgi/Dokumente/Kunden/geschützt')).toBe(
			'Dokumente › Kunden › geschützt'
		);
		expect(folderShort('C:\\Users\\Ana\\Kunden\\geschützt')).toBe('Ana › Kunden › geschützt');
		expect(folderShort('C:\\AppData\\Local\\org.unname.desktop\\Exports\\unname 2026-03-09')).toBe(
			'Exports › unname 2026-03-09'
		);
		expect(reportFileName({ title: 'Rechnung/Angebot: März' }, t)).toBe(
			'Prüfbericht – Rechnung Angebot März.txt'
		);
	});

	it('lists expired files for reloading (E9)', () => {
		expect(
			expired([
				{ id: 'j-1', name: 'a.pdf', status: 'expired' },
				{ id: 'j-2', name: 'b.pdf', status: 'review' },
				{ id: 'j-3', name: 'c.pdf', status: 'unavailable' }
			])
		).toEqual([{ id: 'j-1', name: 'a.pdf' }]);
	});

	it('lists all files that need their original again (E9, draft)', () => {
		expect(
			needingOriginal([
				{ id: 'j-1', name: 'a.pdf', status: 'expired' },
				{ id: 'j-2', name: 'b.pdf', status: 'review' },
				{ id: 'j-3', name: 'c.pdf', status: 'unavailable' }
			])
		).toEqual([
			{ id: 'j-1', name: 'a.pdf' },
			{ id: 'j-3', name: 'c.pdf' }
		]);
	});
});

describe('Export history (draft AS3)', () => {
	const anonymous = {
		method: 'irreversible' as const,
		style: 'placeholder' as const,
		categories: ['finance_ids', 'names'],
		anonymize: true
	};
	const pseudonym = {
		method: 'reversible' as const,
		style: 'surrogates' as const,
		categories: ['finance_ids', 'names'],
		anonymize: false
	};
	const history = {
		...entry([file('j-1', 'Rechnung.pdf', output())], 'reversible'),
		draft_revision: 5,
		saved_revision: 4,
		exports: [
			{
				id: 'x-1',
				saved_at: '2026-11-14T09:00:00Z',
				masking: anonymous,
				directory: '/Daten/alt',
				files: [
					{
						file_id: 'j-1',
						name: 'Rechnung.pdf',
						format: 'pdf',
						path: '/Daten/alt/Rechnung_geschützt.pdf',
						output: output({ label: 'anonymous', masked: 20 })
					}
				]
			},
			{
				id: 'x-2',
				saved_at: '2026-11-14T10:00:00Z',
				masking: pseudonym,
				directory: '/Daten/neu',
				files: [
					{
						file_id: 'j-1',
						name: 'Rechnung.pdf',
						format: 'pdf',
						path: '/Daten/neu/Rechnung_geschützt (2).pdf',
						output: output({ masked: 9, sha256: 'a'.repeat(64), size_bytes: 123 })
					}
				]
			}
		]
	} as Entry;

	it('shows the latest save on top, earlier ones below', () => {
		expect(savings(history).map((saving) => saving.id)).toEqual(['x-2', 'x-1']);
		const last = lastSaving(history);
		expect(last.folder).toBe('/Daten/neu');
		expect(savedLines(last, t, history)[0]).toMatchObject({
			number: 1,
			name: 'Rechnung_geschützt (2).pdf',
			canAccess: true
		});
		expect(savedLines(savings(history)[1], t, history)[0].masked).toBe(20);
		expect(savedNum(history)).toBe(1);
	});

	it('recognizes legacy data without export history as a single save', () => {
		const alt = entry([file('j-1', 'Rechnung.pdf', output())]);
		expect(savings(alt)).toHaveLength(1);
		expect(savings(alt)[0]).toMatchObject({ id: null, folder: alt.output_dir });
		expect(savings(entry([file('j-1', 'a.pdf', null)]))).toEqual([]);
	});

	it('never offers an unrelated parent when no masked copies were saved', () => {
		const unchanged = output({ status: 'unchanged', name: null, masked: 0 });
		const legacy = entry([file('j-1', 'a.pdf', unchanged)]);
		expect(lastFolder(legacy)).toBeNull();
		expect(lastSaving(legacy).folder).toBeNull();
		const last = history.exports![1];
		const current = {
			...history,
			exports: [
				history.exports![0],
				{ ...last, files: [{ ...last.files![0], output: unchanged, path: null }] }
			]
		};
		expect(lastFolder(current)).toBeNull();
		expect(savings(current).map((save) => save.folder)).toEqual([null, '/Daten/alt']);
	});

	it('provides restore while a save was reversible', () => {
		expect(returnPath(history)).toBe('restore');
		const onlyAnonymous = { ...history, exports: history.exports!.slice(0, 1) } as Entry;
		expect(returnPath(onlyAnonymous)).toBe('level3');
	});

	it('tracks whether work continued after save', () => {
		expect(sinceTheSaveChanged(history)).toBe(true);
		expect(sinceTheSaveChanged({ draft_revision: 4, saved_revision: 4 })).toBe(false);
		expect(sinceTheSaveChanged({ draft_revision: 4, saved_revision: null })).toBe(false);
	});

	it('describes the masking method and style of each export', () => {
		expect(methodText(anonymous, t)).toBe('Absolute Anonymisierung');
		expect(methodText(pseudonym, t)).toBe('Pseudonymisierung (Erfundene Namen)');
	});
});

describe('entry report', () => {
	const facts: EntryReportResponse = {
		entry_id: 'e-1',
		title: 'Rechnung',
		created_at: '2026-10-23T09:00:00Z',
		saved_at: '2026-10-23T09:30:00Z',
		masking: {
			method: 'irreversible',
			style: 'placeholder',
			categories: ['finance_ids', 'names', 'locations'],
			anonymize: false
		},
		protection_level: 2,
		app_version: '0.1.0',
		profile_version: 'grundprofil@1.0.0',
		files: [
			{
				id: 'j-1',
				name: 'Rechnung_geschützt.pdf',
				format: 'pdf',
				pages: 2,
				ocr_used: false,
				source_changed: true,
				output: output({
					label: 'irreversible',
					masked: 4,
					masked_by_category: { names: 3, locations: 1 },
					rendered_pages: 2,
					text_extraction_checked: true,
					sha256: 'a'.repeat(64),
					audit_id: 7,
					residual_risk: 'warning',
					residual_classes: ['date_time', 'location_region'],
					anonymous_blockers: ['not_requested', 'residual_risk']
				})
			},
			{
				id: 'j-2',
				name: 'Notiz.txt',
				format: 'txt',
				pages: null,
				ocr_used: false,
				source_changed: false,
				output: output({ status: 'unchanged', label: null, masked: 0 })
			}
		],
		totals: output({
			masked: 4,
			masked_by_category: { names: 3, locations: 1 },
			decided_by_user: 2,
			masked_without_decision: 1,
			residual_risk: 'warning',
			residual_classes: ['date_time', 'location_region']
		})
	};

	it('includes technical term, counters, origin and review data in UI language', () => {
		const text = entryReportAsText(entryReport(facts, t, (iso) => iso.slice(0, 10)));
		expect(text).toContain('Prüfbericht – Rechnung');
		expect(text).toContain('Methode: Anonymisierung');
		expect(text).toContain('Ersatz-Stil: Platzhalter');
		expect(text).toContain(
			'Kategorien: Konto-, Ausweis- & Zugangsdaten, Namen & Geburtsdaten, Orte'
		);
		expect(text).toContain('Maskierte Stellen: 4');
		expect(text).toContain('  Namen & Geburtsdaten: 3');
		expect(text).toContain('Beim Speichern ohne Entscheidung maskiert: 1');
		expect(text).toContain(
			'Dauerhaft maskiert (Schwärzung – noch nicht anonym), 4 Stellen maskiert, PDF-Prüfung: 2 Seiten gerendert'
		);
		expect(text).toContain('Befund – Datums- und Zeitangaben, Orts- und Regionsangaben');
		expect(text).toContain('Auditeintrag: #7');
		expect(text).toContain('2. Notiz.txt: keine Stelle zu maskieren – keine Kopie');
		expect(text).toContain('neu eingelesen und hatte sich seit dem ersten Einlesen geändert');
		expect(text).toContain('Die Originale wurden nicht verändert');
	});

	it('describes what happened to scans and images', () => {
		expect(outputNotices(output({ scan_text_layer: true }), t)).toEqual([
			'Scan übermalt, mit Textebene'
		]);
		expect(outputNotices(output({ from_scan: true, readback_failed: true }), t)).toEqual([
			'Als Text gespeichert – Code im Bild nicht sicher lesbar'
		]);
		// Older entries only have the legacy label "Text from image".
		expect(outputNotices(output({ from_scan: true }), t)).toEqual(['Text aus dem Bild']);
		expect(outputNotices(output(), t)).toEqual([]);
	});

	it('says when a file could not be edited in its own format', () => {
		expect(outputNotices(output({ saved_as_text: true }), t)).toEqual([
			'Als Text gespeichert – im Originalformat nicht sicher möglich'
		]);
		// The reason is more precise if OCR could not read a code.
		expect(outputNotices(output({ saved_as_text: true, readback_failed: true }), t)).toEqual([
			'Als Text gespeichert – Code im Bild nicht sicher lesbar'
		]);
		expect(outputNotices(output({ name: 'brief.docx', removed_pictures: 2 }), t)).toEqual([
			'2 Bilder entfernt'
		]);
		expect(outputNotices(output({ name: 'kunden.xlsx', removed_pictures: 1 }), t)).toEqual([
			'ein Bild oder Diagramm entfernt'
		]);
		expect(outputNotices(output({ picture_pages: 1 }), t)).toEqual([
			'eine Seite als Bild gespeichert'
		]);
		expect(outputNotices(output({ picture_pages: 3, blackened_codes: 2 }), t)).toEqual([
			'3 Seiten als Bild gespeichert',
			'2 nicht lesbare Codes geschwärzt'
		]);
	});
});

describe('Files that are missing from a save', () => {
	const part = {
		...entry([]),
		exports: [
			{
				id: 'x-1',
				saved_at: '2026-12-27T09:00:00Z',
				masking: entry([]).masking,
				directory: '/Kunden/geschützt',
				files: [{ file_id: 'j-1', name: 'a.pdf', format: 'pdf', output: output() }],
				not_saved: [{ name: 'passwort.pdf', code: 'extraction_failed' }]
			}
		]
	} as Entry;

	it('are counted and keep their reason', () => {
		expect(partlySaved(part)).toEqual({ n: 1, total: 2 });
		expect(lastSaving(part).notSaved).toEqual(part.exports![0].not_saved);
	});

	it('do not show up if everything was saved', () => {
		const complete = { ...part, exports: [{ ...part.exports![0], not_saved: [] }] } as Entry;
		expect(partlySaved(complete)).toBeUndefined();
		expect(partlySaved(entry([]))).toBeUndefined();
	});
});

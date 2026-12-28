import { expect, test, type Page } from '@playwright/test';
import { MODELS, MODELS_INSTALLED, board, harness, open } from './harness.js';

/**
 * Initial setup and settings ›
 * Models & storage.
 *
 * The shell is simulated (`huelle.ts`): it reports `setup_required`,
 * accepts `models_*` commands, and the test supplies its events
 * (`models://progress`, `sidecar://status`). We verify what the UI does
 * with those events and what it sends back to the shell.
 */

async function event(page: Page, name: string, payload: unknown): Promise<void> {
	await page.evaluate(
		([n, p]) => (window as unknown as { __EMIT__: (n: string, p: unknown) => void }).__EMIT__(n, p),
		[name, payload] as const
	);
}

function progress(
	component: string | null,
	state: string,
	received = 0,
	total = 0,
	error?: string
) {
	return {
		component,
		state,
		received,
		total,
		error: error ? { code: error, message: '' } : null
	};
}

const READY = {
	status: { state: 'ready', port: 51234, pid: 4242, version: '0.1.0' },
	restarts: 1,
	changed_at: '2026-10-24T09:00:00Z',
	can_upload: true,
	can_export: true,
	setup_required: false
};

test('Initial setup: selection, download with progress, "The necessary is here", start', async ({
	context,
	page
}) => {
	const { capture } = await harness(context, { setup: true });
	await open(page);

	// The switch leads to the setup view on first detection.
	await expect(page).toHaveURL(/\/setup$/);
	await expect(
		page.getByRole('heading', { name: 'Einmal einrichten – danach bleibt alles auf diesem Gerät.' })
	).toBeVisible();
	await expect(page.getByText('Gesamt 784 MB')).toBeVisible();
	// light and dark.
	await board(page, '0-setup');

	// Name detection is required; at least one language pack stays selected,
	// OCR can be deselected.
	await expect(page.getByRole('checkbox', { name: 'Namenserkennung' })).toBeDisabled();
	const ocr = page.getByRole('checkbox', { name: 'Texterkennung für Fotos und Scans' });
	await ocr.click();
	await expect(ocr).toHaveAttribute('aria-checked', 'false');
	const english = page.getByRole('checkbox', { name: 'Englisch' });
	await english.click();
	await expect(english).toHaveAttribute('aria-checked', 'false');
	const german = page.getByRole('checkbox', { name: 'Deutsch' });
	await german.click();
	await expect(german).toHaveAttribute('aria-checked', 'true');
	// Second opinion is optional and pre-selected.
	const secondOpinion = page.getByRole('checkbox', { name: 'Zweitmeinung' });
	await expect(secondOpinion).toHaveAttribute('aria-checked', 'true');
	await secondOpinion.click();
	await expect(secondOpinion).toHaveAttribute('aria-checked', 'false');

	const start = page.getByRole('button', { name: /612 MB herunterladen/ });
	await start.click();
	await expect
		.poll(() => capture.commands.find((b) => b.command === 'models_download')?.args)
		.toEqual({ components: ['ner', 'de'] });

	await expect(page.getByRole('heading', { name: 'Wird heruntergeladen' })).toBeVisible();
	await event(page, 'models://progress', progress('ner', 'downloading', 298_693_053, 597_386_105));
	await expect(page.getByText('50 % von 597 MB').first()).toBeVisible();
	await expect(page.getByText('nicht ausgewählt')).toHaveCount(3);
	await expect(page.getByRole('button', { name: 'Loslegen' })).toBeDisabled();

	await event(page, 'models://progress', progress('ner', 'installed', 597_386_105, 597_386_105));
	await event(page, 'models://progress', progress('de', 'installed', 14_639_490, 14_639_490));
	await expect(page.getByText('2 von 2 fertig')).toBeVisible();
	await expect(page.getByText('597 MB heruntergeladen')).toBeVisible();
	await expect(page.getByText('Die benötigten Erkennungsmodelle sind installiert.')).toBeVisible();
	await expect(page.getByText('Die Erkennung wird gestartet – einen Moment noch.')).toBeVisible();

	// The finished download survives automatic retries and offers recovery when they stop.
	await page.evaluate(
		(overview) => {
			(window as unknown as Record<string, unknown>).__models__ = overview;
		},
		{
			...MODELS,
			components: MODELS.components.map((part) =>
				part.id === 'ner' || part.id === 'de' ? { ...part, state: 'installed' } : part
			)
		}
	);
	await event(page, 'models://progress', progress(null, 'finished'));
	const unreachable = (restarting: boolean) => ({
		...READY,
		status: { state: 'unreachable', reason: 'process exited', restarting },
		can_upload: false,
		can_export: false,
		setup_required: null
	});
	await event(page, 'sidecar://status', unreachable(true));
	await expect(page.getByText('Die Erkennung wird gestartet – einen Moment noch.')).toBeVisible();
	await expect(page.getByRole('button', { name: 'Neu starten' })).toHaveCount(0);
	await event(page, 'sidecar://status', unreachable(false));
	await expect(page.getByRole('status')).toContainText('Gerade nicht verfügbar');
	await expect(page.getByText('Die Erkennung wird gestartet – einen Moment noch.')).toHaveCount(0);
	await page.getByRole('button', { name: 'Neu starten' }).click();
	await expect
		.poll(() => capture.commands.some(({ command }) => command === 'restart_sidecar'))
		.toBe(true);

	// Only after the "Deposit" gate releases does the start button become active.
	await event(page, 'sidecar://status', READY);
	const getStarted = page.getByRole('button', { name: 'Loslegen' });
	await expect(getStarted).toBeEnabled();
	await getStarted.click();
	await expect(page.getByRole('radio', { name: 'Dokumente' })).toBeVisible();
});

test('First start: setup opens while detection is still starting', async ({ context, page }) => {
	// The shell reports missing models from its own folder; the service itself
	// can take a minute to start on a slow machine, and the setup must not wait.
	await harness(context, { setup: true, ready: false });
	await open(page);

	await expect(page).toHaveURL(/\/setup$/);
	await expect(page.getByRole('checkbox', { name: 'Namenserkennung' })).toBeDisabled();
	await expect(page.getByRole('button', { name: /784 MB herunterladen/ })).toBeEnabled();

	// "Set up later" shows the pending setup, not "Getting ready".
	await page.getByRole('link', { name: 'Später einrichten' }).click();
	await expect(page.getByRole('status').filter({ hasText: 'Einrichtung steht aus' })).toBeVisible();
	await expect(page.getByRole('status').filter({ hasText: 'Wird vorbereitet' })).toHaveCount(0);
});

test('Bundled detection and German let the user leave setup with an empty download folder', async ({
	context,
	page
}) => {
	const { capture } = await harness(context, {
		setup: true,
		ready: false,
		models: MODELS,
		sidecar: (_method, path) =>
			path === '/health'
				? {
						status: 'ok',
						setup_required: false,
						models: {
							ner: { state: 'ready', source: 'bundled' },
							de: { state: 'ready', source: 'bundled' }
						}
					}
				: undefined
	});
	await open(page);
	await expect(page).toHaveURL(/\/setup$/);
	await page.evaluate(() =>
		(window as unknown as { __FREIGEBEN__(setup: boolean): void }).__FREIGEBEN__(false)
	);
	await page.getByRole('button', { name: 'Loslegen' }).click();
	await expect(page.getByRole('radio', { name: 'Dokumente' })).toBeVisible();
	expect(capture.commands.some(({ command }) => command === 'models_download')).toBe(false);
});

test('Setup remembers English selected before the sidecar connects', async ({ context, page }) => {
	const { capture } = await harness(context, { setup: true, ready: false });
	await open(page);
	await page.getByLabel('Sprache der App').selectOption('en');
	await expect(page.locator('html')).toHaveAttribute('lang', 'en');
	expect(capture.requests.filter(({ path }) => path === '/settings')).toHaveLength(0);

	const saved = page.waitForResponse(
		(response) => response.url().endsWith('/settings') && response.request().method() === 'PUT'
	);
	await page.evaluate(() => (window as unknown as Record<string, () => void>).__FREIGEBEN__());
	expect(await (await saved).json()).toMatchObject({ general: { language: 'en' } });
	await expect(page.getByLabel('App language')).toHaveValue('en');
	await expect(page.locator('html')).toHaveAttribute('lang', 'en');
});

test('Initial setup: a tampered file is rejected and reported', async ({ context, page }) => {
	await harness(context, { setup: true });
	await open(page, '/setup');

	await page.getByRole('button', { name: /MB herunterladen/ }).click();
	await event(page, 'models://progress', progress('ner', 'downloading', 1000, 597_386_105));
	await event(
		page,
		'models://progress',
		progress('ner', 'failed', 0, 597_386_105, 'hash_mismatch')
	);
	await expect(page.getByText('fehlgeschlagen', { exact: true })).toBeVisible();
	// Like the shell, the reloaded overview reports the part as missing but keeps its error.
	await page.evaluate(() => {
		const runtime = window as unknown as {
			__models__: { components: { id: string; error: unknown }[] };
		};
		runtime.__models__ = {
			...runtime.__models__,
			components: runtime.__models__.components.map((part) =>
				part.id === 'ner' ? { ...part, error: { code: 'hash_mismatch', message: '' } } : part
			)
		};
	});
	await event(page, 'models://progress', progress(null, 'failed', 0, 0, 'hash_mismatch'));

	await expect(
		page
			.getByRole('alert')
			.filter({ hasText: 'wich von ihrer Prüfsumme ab und wurde verworfen' })
			.first()
	).toBeVisible();
	await expect(page.getByText('fehlgeschlagen', { exact: true })).toBeVisible();
	await expect(page.getByText('wartet (597 MB)')).toHaveCount(0);
	await expect(page.getByRole('button', { name: 'Loslegen' })).toHaveCount(0);
	await page.getByRole('button', { name: 'Zur Auswahl' }).click();
	await expect(page.getByRole('button', { name: /MB herunterladen/ })).toBeEnabled();
});

test('Initial setup: model package from file – rejected then accepted', async ({
	context,
	page
}) => {
	const { capture } = await harness(context, {
		setup: true,
		modelPackage: { error: 'hash_mismatch' }
	});
	await open(page, '/setup');

	const fromFile = page.getByRole('button', { name: /Modellpaket aus Datei installieren/ });
	await fromFile.click();
	await expect(page.getByText(/wich von ihrer Prüfsumme ab/).first()).toBeVisible();
	expect(capture.commands.find((b) => b.command === 'models_import_package')?.args).toEqual({
		title: 'Modellpaket auswählen',
		filter: 'Modellpaket (ZIP)'
	});

	await page.evaluate(
		(fresh) => ((window as unknown as Record<string, unknown>).__modelPackage__ = fresh),
		MODELS_INSTALLED
	);
	await fromFile.click();
	await expect(page.getByText('Modellpaket installiert.')).toBeVisible();
	await expect(page.getByText('installiert').first()).toBeVisible();
});

test('No models: "Setup later" shows notice instead of drop, without re-routing', async ({
	context,
	page
}) => {
	await harness(context, { setup: true });
	await open(page);
	await expect(page).toHaveURL(/\/setup$/);

	await page.getByRole('link', { name: 'Später einrichten' }).click();
	await expect(page.getByRole('radio', { name: 'Dokumente' })).toBeVisible();
	const notice = page.getByRole('status').filter({ hasText: 'Einrichtung steht aus' });
	await expect(notice).toBeVisible();
	await expect(
		page.getByText('Erst die Erkennungsmodelle einrichten – danach bleibt alles auf diesem Gerät.')
	).toBeVisible();
	await notice.getByRole('link', { name: 'Einrichten' }).click();
	await expect(page).toHaveURL(/\/setup$/);
});

test('Settings › Models & Storage: review, source, checksums, remove', async ({
	context,
	page
}) => {
	const { capture } = await harness(context, {
		models: MODELS_INSTALLED,
		sidecar: (method, path) =>
			path === '/models' && method === 'GET'
				? {
						components: [
							{
								id: 'ner',
								state: 'ready',
								source: 'download',
								size_bytes: 597_386_105,
								languages: []
							},
							{
								id: 'de',
								state: 'ready',
								source: 'download',
								size_bytes: 15_300_000,
								languages: ['de']
							},
							{
								id: 'en',
								state: 'ready',
								source: 'download',
								size_bytes: 13_400_000,
								languages: ['en']
							},
							{
								id: 'ocr',
								state: 'ready',
								source: 'download',
								size_bytes: 24_029_062,
								languages: ['deu', 'eng']
							}
						],
						total_bytes: 650_115_167,
						setup_required: false
					}
				: undefined
	});
	await open(page);
	await page.getByRole('button', { name: 'Einstellungen' }).click();
	const dialog = page.getByRole('dialog', { name: 'Einstellungen' });
	await dialog.getByRole('button', { name: 'Modelle & Speicher' }).click();

	await expect(dialog.getByText('5 Bestandteile auf diesem Gerät')).toBeVisible();
	await expect(dialog.getByText(/Alle Prüfsummen bestätigt. Letzte Prüfung/)).toBeVisible();
	await expect(dialog.getByText('benötigt')).toBeVisible();

	await dialog.getByRole('button', { name: 'Jetzt prüfen' }).click();
	await expect(page.getByText('Alle Modelle stimmen mit ihren Prüfsummen überein.')).toBeVisible();

	// Custom server: saved only after address provided.
	await dialog.getByLabel('Woher Modelle geladen werden').selectOption('custom');
	await dialog
		.getByLabel('Adresse des eigenen Servers')
		.fill('https://modelle.firma.example/unname');
	await dialog.getByRole('button', { name: 'Übernehmen' }).click();
	await expect
		.poll(() => capture.commands.find((b) => b.command === 'models_set_source')?.args)
		.toEqual({ source: 'custom', customUrl: 'https://modelle.firma.example/unname' });

	await dialog.getByRole('button', { name: 'Liste mit Prüfsummen anzeigen' }).click();
	await expect(dialog.getByText(`sha256 ${'ab'.repeat(32)}`).first()).toBeVisible();

	// Remove prompts for confirmation and mentions the consequences.
	const line = dialog
		.getByRole('listitem')
		.filter({ hasText: 'Texterkennung für Fotos und Scans' });
	await line.getByRole('button', { name: 'Entfernen' }).click();
	const question = page.getByRole('alertdialog');
	await expect(question).toContainText('Texterkennung für Fotos und Scans entfernen?');
	await question.getByRole('button', { name: 'Entfernen' }).click();
	await expect
		.poll(() => capture.commands.find((b) => b.command === 'models_remove')?.args)
		.toEqual({ component: 'ocr' });
	await expect(line.getByRole('button', { name: 'Laden' })).toBeVisible();
	expect(MODELS.components).toHaveLength(5);
});

test('Initial setup: cancelling leads back to the selection', async ({ context, page }) => {
	const { capture } = await harness(context, { setup: true });
	await open(page, '/setup');
	await page.getByRole('button', { name: /MB herunterladen/ }).click();
	await event(page, 'models://progress', progress('ner', 'downloading', 1000, 597_386_105));
	await event(page, 'models://progress', progress('de', 'queued', 0, 14_639_490));

	const cancel = page.getByRole('button', { name: 'Abbrechen' });
	await expect(cancel).toBeInViewport();
	await cancel.click();
	await expect
		.poll(() => capture.commands.some(({ command }) => command === 'models_cancel'))
		.toBe(true);
	// The shell needs a moment to stop and reports progress until then.
	await event(page, 'models://progress', progress('ner', 'downloading', 2000, 597_386_105));
	await event(page, 'models://progress', progress('ner', 'cancelled', 0, 0, 'cancelled'));
	await event(page, 'models://progress', progress(null, 'cancelled', 0, 0, 'cancelled'));

	await expect(page.getByRole('heading', { name: 'Was soll auf dieses Gerät?' })).toBeVisible();
	await expect(page.getByRole('checkbox', { name: 'Zweitmeinung' })).toBeEnabled();
	await expect(page.getByRole('button', { name: /MB herunterladen/ })).toBeEnabled();
});

test('An address that is not applied yet blocks the download', async ({ context, page }) => {
	const { capture } = await harness(context, { setup: true });
	await open(page, '/setup');
	const start = page.getByRole('button', { name: /MB herunterladen/ });
	await expect(start).toBeEnabled();

	await page.getByLabel('Quelle', { exact: true }).selectOption('custom');
	const address = page.getByLabel('Adresse des eigenen Servers');
	await address.fill('https://modelle.firma.example/unname');
	await expect(start).toBeDisabled();
	await expect(page.getByText('Diese Adresse gilt noch nicht.')).toBeVisible();

	await page.getByRole('button', { name: 'Übernehmen' }).click();
	await expect(page.getByText('Adresse übernommen.')).toBeVisible();
	await expect(start).toBeEnabled();
	await expect(page.getByText('Diese Adresse gilt noch nicht.')).toHaveCount(0);

	// The same holds for a saved address that is being changed.
	await address.fill('https://neu.firma.example/unname');
	await expect(start).toBeDisabled();
	await page.getByLabel('Quelle', { exact: true }).selectOption('github');
	await expect(start).toBeEnabled();
	expect(capture.commands.some(({ command }) => command === 'models_download')).toBe(false);
});

test('Initial setup: a package is shown as an installation, not as a download', async ({
	context,
	page
}) => {
	await harness(context, { setup: true });
	await open(page, '/setup');
	await page.evaluate(() => {
		const runtime = window as unknown as Record<string, unknown>;
		runtime.__modelPackage__ = new Promise((done) => (runtime.__closeDialog__ = done));
	});
	await page.getByRole('button', { name: /Modellpaket aus Datei installieren/ }).click();

	// The file dialog is open: nothing runs yet.
	await expect(page.getByRole('button', { name: /MB herunterladen/ })).toBeDisabled();
	await expect(page.getByRole('heading', { name: 'Was soll auf dieses Gerät?' })).toBeVisible();

	await event(page, 'models://progress', progress('ner', 'verifying', 0, 597_386_105));
	await expect(page.getByRole('heading', { name: 'Wird installiert' })).toBeVisible();
	await expect(page.getByText('Modellpaket wird installiert …')).toBeVisible();
	await expect(page.getByText('wird geprüft …')).toBeVisible();
	await expect(page.getByText('Wird heruntergeladen')).toHaveCount(0);
	await expect(page.getByText('nicht ausgewählt')).toHaveCount(0);

	await page.evaluate((fresh) => {
		(window as unknown as { __closeDialog__: (value: unknown) => void }).__closeDialog__(fresh);
	}, MODELS_INSTALLED);
	await event(page, 'models://progress', progress(null, 'finished'));
	await expect(page.getByText('Modellpaket installiert.')).toBeVisible();
	await expect(page.getByText('installiert', { exact: true })).toHaveCount(5);
});

test('Initial setup: closing the package dialog keeps the selection usable', async ({
	context,
	page
}) => {
	await harness(context, { setup: true });
	await open(page, '/setup');
	// A failed download was on screen before.
	await page.getByRole('button', { name: /MB herunterladen/ }).click();
	await event(page, 'models://progress', progress('ner', 'failed', 0, 0, 'network'));
	await event(page, 'models://progress', progress(null, 'failed', 0, 0, 'network'));
	await expect(page.getByRole('button', { name: 'Zur Auswahl' })).toBeVisible();

	await page.getByRole('button', { name: /Modellpaket aus Datei installieren/ }).click();
	await expect(page.getByRole('heading', { name: 'Was soll auf dieses Gerät?' })).toBeVisible();
	await expect(page.getByRole('button', { name: 'Zur Auswahl' })).toHaveCount(0);
	await expect(page.getByRole('button', { name: /MB herunterladen/ })).toBeEnabled();
});

test('Settings: removing the last language warns that detection stops', async ({
	context,
	page
}) => {
	await harness(context, { models: MODELS_INSTALLED });
	await open(page);
	await page.getByRole('button', { name: 'Einstellungen' }).click();
	const dialog = page.getByRole('dialog', { name: 'Einstellungen' });
	await dialog.getByRole('button', { name: 'Modelle & Speicher' }).click();
	const question = page.getByRole('alertdialog');
	const remove = async (language: string) => {
		await dialog
			.getByRole('listitem')
			.filter({ hasText: `für ${language} Dokumente` })
			.getByRole('button', { name: 'Entfernen' })
			.click();
		await expect(question).toBeVisible();
	};

	await remove('englische');
	await expect(question).not.toContainText('wird nichts mehr erkannt');
	await question.getByRole('button', { name: 'Entfernen' }).click();
	await expect(question).toHaveCount(0);
	await remove('deutsche');
	await expect(question).toContainText('wird nichts mehr erkannt');
});

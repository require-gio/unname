import { expect, test } from '@playwright/test';
import { harness, open } from './harness.js';

const offer = { version: '0.10.0', installable: true };

test('macOS title bar checks on request, reports progress, then waits for restart', async ({
	context,
	page
}) => {
	let finish!: () => void;
	const download = new Promise<void>((resolve) => (finish = resolve));
	const { capture } = await harness(context, {
		updates(command) {
			if (command === 'update_info') return { platform: 'macos', version: '0.9.0' };
			if (command === 'check_update') return offer;
			if (command === 'download_update') return download;
		}
	});
	await open(page);
	const header = page.locator('header[data-tauri-drag-region]');
	await expect(header).toBeVisible();
	expect(capture.commands.some(({ command }) => command === 'check_update')).toBe(false);
	await header.getByRole('button', { name: 'Nach Updates suchen' }).click();
	await header.getByRole('button', { name: 'Update 0.10.0 laden' }).click();
	await expect
		.poll(() => capture.commands.some(({ command }) => command === 'download_update'))
		.toBe(true);
	await page.evaluate(() => {
		const runtime = window as unknown as { __EMIT__: (event: string, value: number) => void };
		runtime.__EMIT__('update://progress', 42);
	});
	await expect(header.getByRole('button', { name: /42 %/ })).toBeDisabled();
	finish();
	const restart = header.getByRole('button', { name: 'Installieren und neu starten' });
	await expect(restart).toBeEnabled();
	expect(capture.commands.some(({ command }) => command === 'install_update')).toBe(false);
	await restart.click();
	await expect(page.getByRole('dialog', { name: 'Update wird installiert …' })).toBeVisible();
	await expect
		.poll(() => capture.commands.filter(({ command }) => command === 'install_update'))
		.toHaveLength(1);
});

test('Windows uses the sidebar and shares status and the startup opt-in with Settings', async ({
	context,
	page
}) => {
	let checks = 0;
	await harness(context, {
		updates(command) {
			if (command === 'update_info') return { platform: 'windows', version: '0.9.0' };
			if (command === 'check_update') return ++checks > 1 ? offer : null;
		}
	});
	await open(page);
	await expect(page.locator('[data-tauri-drag-region]')).toHaveCount(0);
	const sidebar = page.getByRole('complementary');
	await sidebar.getByRole('button', { name: 'Nach Updates suchen' }).click();
	await page.getByRole('button', { name: 'Einstellungen' }).click();
	const dialog = page.getByRole('dialog');
	await expect(dialog.getByText('Installierte Version 0.9.0')).toBeVisible();
	await expect(dialog.getByText('unname ist auf dem neuesten Stand.')).toBeVisible();
	const preference = dialog.getByRole('switch', { name: 'Beim Start nach Updates suchen' });
	await expect(preference).not.toBeChecked();
	await preference.click();
	await expect(preference).toBeChecked();
	await page.keyboard.press('Escape');
	await page.reload();
	await expect(sidebar.getByRole('button', { name: 'Update 0.10.0 laden' })).toBeVisible();
	expect(checks).toBe(2);
});

test('a Microsoft Store install leaves updates to the Store', async ({ context, page }) => {
	const { capture } = await harness(context, {
		updates(command) {
			if (command === 'update_info') return { platform: 'windows', version: '1.0.0', store: true };
		}
	});
	// Opted in earlier with an installer version; the Store version ignores it.
	await context.addInitScript(() => localStorage.setItem('unname.checkUpdatesOnLaunch', 'yes'));
	await open(page);
	const sidebar = page.getByRole('complementary');
	await sidebar.getByRole('button', { name: 'Einstellungen' }).click();
	const dialog = page.getByRole('dialog');
	await expect(dialog.getByText('Installierte Version 1.0.0')).toBeVisible();
	await expect(dialog.getByText('Updates erhalten Sie über den Microsoft Store.')).toBeVisible();
	await expect(dialog.getByText('noch ein zweites Mal')).toHaveCount(0);
	await expect(dialog.getByRole('switch', { name: 'Beim Start nach Updates suchen' })).toHaveCount(
		0
	);
	await dialog.getByRole('button', { name: 'Im Microsoft Store öffnen' }).click();
	await expect
		.poll(() => capture.commands.some(({ command }) => command === 'open_store'))
		.toBe(true);
	await page.keyboard.press('Escape');
	await expect(sidebar.getByRole('button', { name: 'Nach Updates suchen' })).toHaveCount(0);
	await sidebar.getByRole('button', { name: 'Seitenleiste einklappen' }).click();
	await expect(sidebar.getByRole('button', { name: 'Nach Updates suchen' })).toHaveCount(0);
	expect(capture.commands.some(({ command }) => command === 'check_update')).toBe(false);
});

test('the Store version points out a second copy from an installer', async ({ context, page }) => {
	await harness(context, {
		updates(command) {
			if (command === 'update_info')
				return { platform: 'windows', version: '1.0.0', store: true, installer: '0.2.0' };
		}
	});
	await open(page);
	await page.getByRole('complementary').getByRole('button', { name: 'Einstellungen' }).click();
	await expect(
		page.getByRole('dialog').getByText('Version 0.2.0 aus einer Installationsdatei')
	).toBeVisible();
});

test('a failed download allows retry and an unsigned release opens only GitHub', async ({
	context,
	page
}) => {
	let signed = true;
	const { capture } = await harness(context, {
		updates(command) {
			if (command === 'update_info') return { platform: 'windows', version: '0.9.0' };
			if (command === 'check_update') return { ...offer, installable: signed };
			if (command === 'download_update') throw new Error('offline');
		}
	});
	await open(page);
	const check = page.getByRole('button', { name: 'Nach Updates suchen' });
	await check.click();
	const download = page.getByRole('button', { name: 'Update 0.10.0 laden' });
	await download.click();
	await expect(page.getByText(/Das Update konnte nicht geladen werden/)).toBeVisible();
	await expect(download).toBeEnabled();
	signed = false;
	await page.reload();
	await check.click();
	await page.getByRole('button', { name: 'Version 0.10.0 auf GitHub' }).click();
	await expect
		.poll(() => capture.commands.some(({ command }) => command === 'open_releases'))
		.toBe(true);
	expect(capture.commands.filter(({ command }) => command === 'download_update')).toHaveLength(1);
	expect(capture.commands.some(({ command }) => command === 'install_update')).toBe(false);
});

test('cancelling a restart preserves unsaved text and leaves the verified update ready', async ({
	context,
	page
}) => {
	const { capture } = await harness(context, {
		updates(command) {
			if (command === 'update_info') return { platform: 'macos', version: '0.9.0' };
			if (command === 'check_update') return offer;
		}
	});
	await open(page);
	await page.evaluate(() => {
		const runtime = window as unknown as { __EMIT__: (event: string, value: unknown) => void };
		runtime.__EMIT__('menu://action', { action: 'check_update' });
	});
	await page.getByRole('button', { name: 'Update 0.10.0 laden' }).click();
	await page.getByRole('radio', { name: 'Text' }).click();
	await page.getByLabel('Ihr Text').fill('Entwurf');
	const restart = page.getByRole('button', { name: 'Installieren und neu starten' });
	await restart.click();
	const confirm = page.getByRole('alertdialog', { name: 'unname neu starten?' });
	await expect(confirm).toBeVisible();
	await confirm.getByRole('button', { name: 'Abbrechen' }).click();
	// The closing dialog stays in the page for a moment, with a button of the same name.
	await expect(confirm).toHaveCount(0);
	await expect(restart).toBeEnabled();
	await expect(page.getByLabel('Ihr Text')).toHaveValue('Entwurf');
	expect(capture.commands.some(({ command }) => command === 'install_update')).toBe(false);
});

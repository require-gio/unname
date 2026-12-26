#!/usr/bin/env node
/**
 * Build the separate download and installation XPC services and place them in
 * app/src-tauri/binaries/. From there Tauri copies it via `bundle.macOS.files`
 * to Contents/XPCServices.
 *
 * Only the downloader gets sandbox and network entitlements. The installer
 * must be able to exchange the enclosing app bundle outside its sandbox.
 * It refuses all requests without the embedded release verification key.
 *
 * Usage:
 *   node scripts/build-download-xpc.mjs --target aarch64-apple-darwin
 *        [--identity "Developer ID Application: …"]
 */

import { spawnSync } from 'node:child_process';
import { cpSync, mkdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { resolve } from 'node:path';

const ROOT = resolve(import.meta.dirname, '..');
const PACKAGE = resolve(ROOT, 'download-xpc');
export const SERVICE_NAME = 'org.unname.desktop.download';
const ENTITLEMENTS = resolve(PACKAGE, 'Entitlements.plist');

const ARCHITECTURES = {
	'aarch64-apple-darwin': 'arm64',
	'x86_64-apple-darwin': 'x86_64'
};

const args = process.argv.slice(2);
const target = valueOf('--target');
const identity = valueOf('--identity') ?? '-';
const architecture = ARCHITECTURES[target];
if (!architecture) fail(`Kein macOS-Ziel: ${target ?? '(fehlt)'}`);

const swiftArgs = ['build', '-c', 'release', '--package-path', PACKAGE, '--arch', architecture];
run('swift', swiftArgs);
// The output location depends on the SwiftPM version; SwiftPM names it itself.
const binPath = spawnSync('swift', [...swiftArgs, '--show-bin-path'], { encoding: 'utf8' });
if (binPath.status !== 0) fail(`swift build --show-bin-path: ${binPath.stderr}`);
const version = JSON.parse(
	readFileSync(resolve(ROOT, 'app', 'src-tauri', 'tauri.conf.json'), 'utf8')
).version;
const template = readFileSync(resolve(PACKAGE, 'Info.plist'), 'utf8').replaceAll(
	'<string>0.0.0</string>',
	`<string>${version}</string>`
);
const key = process.env.UNNAME_UPDATE_PUBLIC_KEY ?? '';
if (key && !/^[a-zA-Z0-9+/]{43}=$/.test(key)) fail('Invalid update public key.');

for (const name of ['download', 'install']) {
	const executable = `unname-${name}`;
	const bundle = resolve(ROOT, 'app', 'src-tauri', 'binaries', `org.unname.desktop.${name}.xpc`);
	rmSync(bundle, { recursive: true, force: true });
	mkdirSync(resolve(bundle, 'Contents', 'MacOS'), { recursive: true });
	cpSync(resolve(binPath.stdout.trim(), executable), resolve(bundle, 'Contents', 'MacOS', executable));
	const plist = name === 'download' ? template : template
		.replaceAll('unname-download', executable)
		.replaceAll(SERVICE_NAME, 'org.unname.desktop.install')
		.replace('<dict>', `<dict>\n\t<key>UpdatePublicKey</key><string>${key}</string>`);
	writeFileSync(resolve(bundle, 'Contents', 'Info.plist'), plist, 'utf8');

	const signing = ['--force', '--options', 'runtime', '--sign', identity];
	if (name === 'download') signing.push('--entitlements', ENTITLEMENTS);
	if (identity !== '-') signing.push('--timestamp');
	run('codesign', [...signing, bundle]);
	run('codesign', ['--verify', '--strict', '--verbose=2', bundle]);
	if (name === 'download') verifyEntitlements(bundle);
}

/** Exact sandbox and network.client – nothing else, especially no inherit. */
function verifyEntitlements(path) {
	const result = spawnSync('codesign', ['--display', '--entitlements', ':-', path], {
		encoding: 'utf8'
	});
	if (result.status !== 0) fail(`Entitlements des Dienstes unlesbar: ${result.stderr}`);
	const keys = [...result.stdout.matchAll(/<key>([^<]+)<\/key>\s*<true\s*\/>/g)].map((m) => m[1]);
	const expected = ['com.apple.security.app-sandbox', 'com.apple.security.network.client'];
	if (keys.sort().join(',') !== expected.sort().join(',')) {
		fail(`Der Dienst trägt unerwartete Entitlements: ${keys.join(', ')}`);
	}
}

function valueOf(name) {
	const index = args.indexOf(name);
	if (index === -1) return undefined;
	const value = args[index + 1];
	if (!value || value.startsWith('--')) fail(`${name} braucht einen Wert.`);
	return value;
}

function run(command, commandArgs) {
	const result = spawnSync(command, commandArgs, { cwd: ROOT, stdio: 'inherit', shell: false });
	if (result.error) fail(`${command} konnte nicht gestartet werden: ${result.error.message}`);
	if (result.status !== 0) fail(`${command} ist mit Exit-Code ${result.status} fehlgeschlagen.`);
}

function fail(message) {
	console.error(`\n  ✗ ${message}\n`);
	process.exit(1);
}

import { invoke, isTauri } from '@tauri-apps/api/core';
import { listen } from '@tauri-apps/api/event';
import { toast } from 'svelte-sonner';
import type { MessageKey } from '#lib/i18n/translate.js';
import { entryViewModel } from './entry.svelte.js';
import { history } from './history.svelte.js';
import { t } from './i18n.svelte.js';

type Info = {
	platform: 'macos' | 'windows';
	version: string;
	store?: boolean;
	/** Version of a second copy from an installer, only reported by the Store version. */
	installer?: string | null;
};
type Offer = { version: string; installable: boolean };
type Phase = 'idle' | 'checking' | 'current' | 'available' | 'downloading' | 'ready' | 'installing';
const STARTUP = 'unname.checkUpdatesOnLaunch';

class Updates {
	info = $state<Info | null>(null);
	phase = $state<Phase>('idle');
	offer = $state<Offer | null>(null);
	error = $state<MessageKey | null>(null);
	percent = $state(0);
	onLaunch = $state(false);
	confirmRestart = $state(false);

	get busy() {
		return this.phase === 'checking' || this.phase === 'downloading' || this.phase === 'installing';
	}

	/** The Microsoft Store installs updates itself, so the app never looks for any. */
	get fromStore() {
		return this.info?.store ?? false;
	}

	async initialize() {
		if (!isTauri()) return;
		this.info = await invoke<Info | null>('update_info').catch(() => null);
		if (!this.info || this.fromStore) return;
		try {
			this.onLaunch = localStorage.getItem(STARTUP) === 'yes';
		} catch {
			// Without a saved opt-in, startup stays offline.
		}
		if (this.onLaunch) await this.check(true);
	}

	setOnLaunch(enabled: boolean) {
		try {
			localStorage.setItem(STARTUP, enabled ? 'yes' : 'no');
			this.onLaunch = enabled;
		} catch {
			toast.error(t('settings.error.notSaved'));
		}
	}

	async check(background = false) {
		if (this.fromStore || this.busy || this.phase === 'ready') return;
		this.phase = 'checking';
		this.offer = null;
		this.error = null;
		try {
			this.offer = await invoke<Offer | null>('check_update');
			this.phase = this.offer ? 'available' : 'current';
			if (!this.offer && !background) toast.success(t('updates.current'));
		} catch {
			this.phase = 'idle';
			this.error = 'updates.checkFailed';
			if (!background) toast.error(t(this.error));
		}
	}

	async releases(version: 'latest' | 'installed' = 'latest') {
		try {
			await invoke('open_releases', { installed: version === 'installed' });
		} catch {
			toast.error(t('updates.openFailed'));
		}
	}

	async openStore() {
		try {
			await invoke('open_store');
		} catch {
			toast.error(t('updates.store.openFailed'));
		}
	}

	async download() {
		if (this.phase !== 'available' || !this.offer?.installable) return;
		this.phase = 'downloading';
		this.percent = 0;
		this.error = null;
		try {
			const stop = await listen<number>('update://progress', ({ payload }) => {
				this.percent = payload;
			});
			try {
				await invoke('download_update');
			} finally {
				stop();
			}
			this.phase = 'ready';
		} catch (error) {
			this.phase = 'available';
			this.error = error === 'verification' ? 'updates.verification' : 'updates.downloadFailed';
			toast.error(t(this.error));
		}
	}

	async install() {
		if (this.phase !== 'ready') return;
		if (
			history.running ||
			entryViewModel.saves ||
			entryViewModel.rereads ||
			entryViewModel.detectsAgain
		) {
			toast.error(t('updates.busy'));
			return;
		}
		this.phase = 'installing';
		this.error = null;
		try {
			await entryViewModel.flush();
		} catch {
			this.phase = 'ready';
			toast.error(t('entry.flushFailed'));
			return;
		}
		try {
			await invoke('install_update');
		} catch (error) {
			this.phase = error === 'busy' ? 'ready' : 'available';
			this.error = error === 'busy' ? 'updates.busy' : 'updates.installFailed';
			toast.error(t(this.error));
		}
	}
}

export const updates = new Updates();

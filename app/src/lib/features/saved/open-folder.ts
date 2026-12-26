import { toast } from 'svelte-sonner';
import { openFolder } from '#lib/sidecar/save.js';
import { t } from '#lib/state/i18n.svelte.js';

export async function openSavedFolder(path: string | null): Promise<void> {
	if (!path) return;
	try {
		await openFolder(path);
	} catch {
		toast.error(t('saved.folderError'));
	}
}

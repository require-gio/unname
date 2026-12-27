<script lang="ts">
	import { t } from '#lib/state/i18n.svelte.js';
	import { folderShort } from '#lib/saved/saved.js';
	import Icon from '#lib/ui/Icon.svelte';
	import { openSavedFolder } from './open-folder.js';

	let { folder }: { folder: string } = $props();
</script>

<button
	type="button"
	class="group flex min-w-0 items-center gap-3.5 rounded-sm text-left text-muted @max-[42rem]:gap-2.5"
	title={folder}
	onclick={() => openSavedFolder(folder)}
>
	<Icon name="folder" size={22} strokeWidth={1.5} />
	<span class="flex min-w-0 flex-col">
		<span class="text-caption text-subtle">{t('saved.in')}</span>
		<span
			class="text-label wrap-anywhere group-hover:text-link group-hover:underline group-hover:underline-offset-3"
			>{folderShort(folder)}</span
		>
	</span>
</button>

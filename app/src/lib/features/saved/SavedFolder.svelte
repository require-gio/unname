<script lang="ts">
	import { t } from '#lib/state/i18n.svelte.js';
	import { folderShort } from '#lib/saved/saved.js';
	import { openSavedFolder } from './open-folder.js';

	let { folder }: { folder: string } = $props();
	const gradient = $props.id();
</script>

<button
	type="button"
	class="group flex min-w-0 items-center gap-3.5 rounded-sm text-left"
	title={folder}
	onclick={() => openSavedFolder(folder)}
>
	<svg width="45" height="42" viewBox="0 0 48 44" class="shrink-0" aria-hidden="true">
		<defs>
			<linearGradient id={gradient} x2="0.35" y2="1">
				<stop stop-color="var(--link)" />
				<stop offset="1" stop-color="var(--ai-line)" />
			</linearGradient>
		</defs>
		<path class="fill-tint-line" d="M2 10a5 5 0 0 1 5-5h10q2 0 4 2l3 3h17a5 5 0 0 1 5 5v19H2z" />
		<rect class="fill-tint-ink-strong" x="6" y="12" width="36" height="20" rx="2" />
		<path
			fill="url(#{gradient})"
			class="stroke-link"
			stroke-width=".6"
			d="M1.5 19a4 4 0 0 1 4-4h37a4 4 0 0 1 4 4L45 35a5 5 0 0 1-5 4.5H8A5 5 0 0 1 3 35Z"
		/>
	</svg>
	<span class="flex min-w-0 flex-col gap-0.5">
		<span class="text-meta text-muted">{t('saved.in')}</span>
		<span class="text-lead font-semibold wrap-anywhere group-hover:text-link"
			>{folderShort(folder)}</span
		>
	</span>
</button>

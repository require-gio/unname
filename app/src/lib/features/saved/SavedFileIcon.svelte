<script lang="ts">
	import Icon from '#lib/ui/Icon.svelte';
	import { fileKind, type FileKind } from '#lib/ui/file.js';
	import type { IconName } from '#lib/ui/icons.js';

	/** Outline only; the file name next to it names the format. */
	let { name }: { name: string } = $props();

	const DISPLAY: Record<FileKind, { icon: IconName; color: string }> = {
		pdf: { icon: 'document', color: 'text-red-ink' },
		doc: { icon: 'document', color: 'text-blue-ink' },
		table: { icon: 'table', color: 'text-green-ink' },
		image: { icon: 'picture', color: 'text-green-ink' },
		text: { icon: 'document', color: 'text-muted' }
	};
	const display = $derived(DISPLAY[fileKind(name).kind]);
</script>

<Icon name={display.icon} size={22} strokeWidth={1.5} class={display.color} />

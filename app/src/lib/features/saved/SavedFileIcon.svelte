<script lang="ts">
	import { fileKind } from '#lib/ui/file.js';

	let { name }: { name: string } = $props();
	const type = $derived(fileKind(name));
	const extension = $derived(name.split('.').at(-1)?.toUpperCase());
	const colors = {
		pdf: 'text-red-ink',
		doc: 'text-blue-ink',
		table: 'text-green-ink',
		image: 'text-green-ink',
		text: 'text-muted'
	};
</script>

<svg class="h-11 w-9.5 shrink-0 {colors[type.kind]}" viewBox="0 0 38 44" aria-hidden="true">
	<path
		d="M7 2h16l10 10v26a4 4 0 0 1-4 4H7a4 4 0 0 1-4-4V6a4 4 0 0 1 4-4Z"
		fill="currentColor"
		fill-opacity=".12"
		stroke="currentColor"
		stroke-opacity=".6"
	/>
	<path d="M23 2v7a3 3 0 0 0 3 3h7Z" fill="currentColor" fill-opacity=".83" />
	<path
		d="M9 12h8M9 17h15"
		stroke="currentColor"
		opacity=".65"
		stroke-width="1.5"
		stroke-linecap="round"
	/>
	<rect x="1" y="23" width="36" height="14" rx="3" fill="currentColor" />
	<text
		x="19"
		y="33.5"
		text-anchor="middle"
		class="fill-surface font-sans font-bold"
		font-size="9.5"
		>{extension === 'DOCX' || extension === 'XLSX' ? extension : type.shortCode}</text
	>
</svg>

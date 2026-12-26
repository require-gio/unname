<script lang="ts" module>
	import type { RedactionArea } from '#lib/sidecar/api.gen.js';

	export interface RedactionTool {
		drawing: boolean;
		areas: readonly RedactionArea[];
		add: (area: RedactionArea) => void;
		remove: (area: RedactionArea) => void;
	}
</script>

<script lang="ts">
	import { t } from '#lib/state/i18n.svelte.js';
	import type { LayoutPage } from '#lib/sidecar/api.gen.js';

	let {
		page,
		tool,
		original
	}: {
		page: LayoutPage;
		tool: RedactionTool;
		original: boolean;
	} = $props();

	let drag = $state.raw<{ id: number; x: number; y: number } | null>(null);
	let preview = $state.raw<RedactionArea | null>(null);

	function rect(area: RedactionArea) {
		return {
			x: area.x0 * page.width,
			y: area.y0 * page.height,
			width: (area.x1 - area.x0) * page.width,
			height: (area.y1 - area.y0) * page.height
		};
	}

	function point(event: PointerEvent) {
		const frame = (event.currentTarget as SVGRectElement).getBoundingClientRect();
		const clamp = (n: number) => Math.min(1, Math.max(0, n));
		return {
			x: clamp((event.clientX - frame.left) / frame.width),
			y: clamp((event.clientY - frame.top) / frame.height),
			frame
		};
	}

	function start(event: PointerEvent) {
		if (!event.isPrimary || event.button !== 0) return;
		event.preventDefault();
		event.stopPropagation();
		(event.currentTarget as SVGRectElement).setPointerCapture(event.pointerId);
		const { x, y } = point(event);
		drag = { id: event.pointerId, x, y };
	}

	function move(event: PointerEvent) {
		if (drag?.id !== event.pointerId) return;
		const { x, y, frame } = point(event);
		const width = Math.abs(x - drag.x) * frame.width;
		const height = Math.abs(y - drag.y) * frame.height;
		preview =
			width < 3 || height < 3
				? null
				: {
						page: page.index,
						x0: Math.min(drag.x, x),
						y0: Math.min(drag.y, y),
						x1: Math.max(drag.x, x),
						y1: Math.max(drag.y, y)
					};
	}

	function finish(event: PointerEvent) {
		if (drag?.id !== event.pointerId) return;
		move(event);
		if (preview) tool.add(preview);
		cancel();
	}

	function cancel() {
		drag = null;
		preview = null;
	}

	$effect(() => {
		if (!tool.drawing) cancel();
	});
</script>

{#each tool.areas.filter((area) => area.page === page.index) as area (area)}
	<rect
		data-redaction
		{...rect(area)}
		role="button"
		tabindex="0"
		aria-label={t('review.redaction.remove')}
		class={[
			'cursor-pointer stroke-2 hover:stroke-accent focus-visible:stroke-accent',
			original ? 'fill-paper-ink/15 stroke-paper-ink [stroke-dasharray:4_2]' : 'fill-paper-ink'
		]}
		vector-effect="non-scaling-stroke"
		onpointerdown={(event) => event.stopPropagation()}
		onclick={() => tool.remove(area)}
		onkeydown={(event) => {
			if (event.key === 'Enter' || event.key === ' ') {
				event.preventDefault();
				tool.remove(area);
			}
		}}><title>{t('review.redaction.remove')}</title></rect
	>
{/each}
{#if tool.drawing}
	<rect
		data-drawing
		width={page.width}
		height={page.height}
		class="cursor-crosshair touch-none fill-transparent"
		aria-hidden="true"
		onpointerdown={start}
		onpointermove={move}
		onpointerup={finish}
		onpointercancel={cancel}
		onlostpointercapture={cancel}
		onmouseup={(event) => event.stopPropagation()}
	/>
	{#if preview}
		<rect
			{...rect(preview)}
			class="pointer-events-none fill-paper-ink/80 stroke-accent"
			vector-effect="non-scaling-stroke"
		/>
	{/if}
{/if}

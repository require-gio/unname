<script lang="ts">
	import CoachMark from './CoachMark.svelte';
	import { help } from '#lib/state/help.svelte.js';
	import { t } from '#lib/state/i18n.svelte.js';

	/**
	 * Layer for all registered help hints; appears once in the layout.
	 * Clicking anywhere or pressing Escape dismisses the hints.
	 */
	function dismiss(event: MouseEvent) {
		if (!help.on || (event.target instanceof Element && event.target.closest('[data-help-toggle]')))
			return;
		help.ausschalten();
	}

	// The Word preview forwards pointer presses, and native selects can consume the click.
	function dismissOnPress(event: PointerEvent) {
		if (event.target instanceof HTMLIFrameElement || event.target instanceof HTMLSelectElement) {
			help.ausschalten();
		}
	}

	function hotkey(event: KeyboardEvent) {
		if (help.on && event.key === 'Escape' && !event.defaultPrevented) help.ausschalten();
	}
</script>

<svelte:window onkeydown={hotkey} onpointerdowncapture={dismissOnPress} onclickcapture={dismiss} />

{#if help.on}
	{#each help.marken as mark (mark.id)}
		<CoachMark
			id={help.notizId(mark.id)}
			number={mark.number}
			text={t(mark.key, mark.values)}
			page={mark.page}
			anchor={mark.target}
		/>
	{/each}
{/if}

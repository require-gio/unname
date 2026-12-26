<script lang="ts">
	import { page } from '$app/state';
	import { t } from '#lib/state/i18n.svelte.js';
	import { updates } from '#lib/state/updates.svelte.js';
	import { settings } from '#lib/state/settings.svelte.js';
	import { start } from '#lib/state/start.svelte.js';
	import { cn } from '#lib/utils.js';
	import Icon from '#lib/ui/Icon.svelte';
	import Spinner from '#lib/ui/Spinner.svelte';

	let { placement }: { placement: 'header' | 'sidebar' | 'compact' | 'settings' } = $props();

	const compact = $derived(placement === 'compact');
	const highlighted = $derived(updates.phase === 'available' || updates.phase === 'ready');
	const label = $derived.by(() => {
		switch (updates.phase) {
			case 'checking':
				return t('updates.checking');
			case 'available':
				return t(updates.offer?.installable ? 'updates.download' : 'updates.external', {
					version: updates.offer?.version ?? ''
				});
			case 'downloading':
				return t('updates.downloading', { percent: updates.percent });
			case 'ready':
				return t('updates.restart');
			case 'installing':
				return t('updates.installing');
			default:
				return t('updates.check');
		}
	});

	function act() {
		switch (updates.phase) {
			case 'available':
				return updates.offer?.installable ? updates.download() : updates.releases();
			case 'ready':
				// Don't restart from an unlabelled icon. Some screens also hold unsaved text.
				if (compact) return settings.open('general');
				if (start.text || page.params.id) {
					updates.confirmRestart = true;
					return;
				}
				return updates.install();
			default:
				return updates.check();
		}
	}
</script>

<button
	type="button"
	disabled={updates.busy}
	aria-busy={updates.busy || undefined}
	title={compact ? label : undefined}
	onclick={act}
	class={cn(
		'inline-flex shrink-0 items-center gap-2 rounded-md text-label font-medium transition-colors select-none',
		placement === 'header' && 'h-7 rounded-full px-3',
		placement === 'sidebar' && 'mb-1 min-h-9 w-full px-2.5 py-2 text-left text-body',
		placement === 'settings' && 'min-h-9 border border-line-strong px-3',
		compact && 'size-10 justify-center',
		highlighted
			? 'border-transparent bg-accent font-semibold text-on-accent hover:brightness-110'
			: updates.busy
				? 'bg-tint-2 text-tint-ink'
				: 'text-ink-2 hover:bg-surface-2'
	)}
>
	{#if updates.busy}
		<Spinner size={16} />
	{:else}
		<Icon
			name={updates.phase === 'ready'
				? 'restore'
				: updates.offer
					? updates.offer.installable
						? 'herunterladen'
						: 'extern'
					: 'updates'}
			size={placement === 'header' ? 15 : 17}
		/>
	{/if}
	<span aria-live="polite" class={compact ? 'sr-only' : undefined}>{label}</span>
</button>

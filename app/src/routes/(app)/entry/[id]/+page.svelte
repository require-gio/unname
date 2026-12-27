<script lang="ts">
	import HistoryBackLink from '#lib/features/history/HistoryBackLink.svelte';
	import { historyHref } from '#lib/history/links.js';
	import { goto } from '$app/navigation';
	import { resolve } from '$app/paths';
	import { page } from '$app/state';
	import { toast } from 'svelte-sonner';
	import CopiedView from '#lib/features/saved/CopiedView.svelte';
	import SavedView from '#lib/features/saved/SavedView.svelte';
	import DetectionView from '#lib/features/review/DetectionView.svelte';
	import Button from '#lib/ui/Button.svelte';
	import Card from '#lib/ui/Card.svelte';
	import Spinner from '#lib/ui/Spinner.svelte';
	import { sidecarGate } from '#lib/sidecar/gate.svelte.js';
	import { entryViewModel } from '#lib/state/entry.svelte.js';
	import { t } from '#lib/state/i18n.svelte.js';
	import { entryTarget } from '#lib/history/entry-meta.js';

	/**
	 * A single entry from the history.
	 *
	 * UI flow: board “2 · detection running” → overview “review”.
	 * If saved, board “4 · saved”; a copied text gets the same view with both versions.
	 */
	const id = $derived(page.params.id ?? '');
	const view = entryViewModel;
	let restoredEntry = $state<string | null>(null);

	// If the connection is only established after opening, the entry is re-read immediately
	// instead of waiting for the next cycle.
	$effect(() => {
		void sidecarGate.connection;
		if (id) return view.open(id, page.state.inputs);
	});

	const entry = $derived(view.id === id ? view.entry : null);
	$effect(() => {
		// Keep watching the entry until polling reports a reviewable batch.
		// Explicit navigation to the overview and cancellation must stay there.
		if (
			!entry ||
			!view.viewLoaded ||
			restoredEntry === id ||
			page.url.searchParams.get('overview') === '1' ||
			entryTarget(entry, view.view) !== 'review' ||
			entry.files?.some((file) => file.status === 'cancelled')
		)
			return;
		restoredEntry = id;
		const inputs = view.inputs;
		if (inputs && (inputs.rejected.length || inputs.skipped || inputs.shortened)) {
			toast(t('entry.partialImport'));
		}
		void goto(resolve('/(app)/entry/[id]/review', { id }), { replace: true, reset: false });
	});
</script>

{#if view.error === 'missing'}
	<div class="mx-auto flex max-w-[960px] flex-col gap-6 px-10 pt-16 pb-10">
		<Card tone="quiet" gap="lg" class="items-start">
			<p class="text-lead text-muted">{t('entry.notFound')}</p>
			<div class="flex flex-wrap gap-2">
				<Button href={historyHref('all')} icon="allEntries">{t('history.back')}</Button>
				<Button href={resolve('/(app)')} icon="new" variant="ghost">{t('sidebar.new')}</Button>
			</div>
		</Card>
	</div>
{:else if view.error && !entry}
	<div class="mx-auto flex max-w-[960px] flex-col gap-3 px-10 pt-16">
		<HistoryBackLink />
		<p role="alert" class="text-lead text-red-ink">{t('entry.error')}</p>
	</div>
{:else if entry?.kind === 'documents' && entry.status === 'saved'}
	{#key entry.id}<SavedView {entry} />{/key}
{:else if entry?.kind === 'documents'}
	<DetectionView />
{:else if entry}
	{#key entry.id}<CopiedView {entry} />{/key}
{:else}
	<div class="mx-auto max-w-[960px] px-10 pt-16">
		<Spinner size={22} label={t('common.loads')} class="text-subtle" />
	</div>
{/if}

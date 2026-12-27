<script lang="ts">
	import { Tabs } from 'bits-ui';
	import type { Snippet } from 'svelte';
	import HistoryBackLink from '#lib/features/history/HistoryBackLink.svelte';
	import { isTauri } from '@tauri-apps/api/core';
	import { goto } from '$app/navigation';
	import { resolve } from '$app/paths';
	import { toast } from 'svelte-sonner';
	import type { MessageKey } from '#lib/i18n/translate.js';
	import type { ReturnPath } from '#lib/saved/saved.js';
	import { listenDropzone, selectFiles, type Selection } from '#lib/sidecar/inputs.js';
	import type { Entry } from '#lib/sidecar/api.gen.js';
	import { sidecarGate } from '#lib/sidecar/gate.svelte.js';
	import { t } from '#lib/state/i18n.svelte.js';
	import Card from '#lib/ui/Card.svelte';
	import Icon from '#lib/ui/Icon.svelte';
	import type { IconName } from '#lib/ui/icons.js';
	import RestoreCard from './RestoreCard.svelte';

	/**
	 * The frame of a finished entry, the same for saved documents and copied texts:
	 * what happened and when, then either the way back as a second tab or the card
	 * that says why there is none.
	 */
	let {
		entry,
		title,
		time,
		subtitle,
		way,
		tabLabel,
		tabIcon,
		restoreHint,
		finalText = 'final.irreversible.text',
		action,
		children
	}: {
		entry: Entry;
		title: string;
		time?: string | null;
		subtitle: string;
		/** `null`: nothing was masked, so there is nothing to say about the way back. */
		way: ReturnPath | null;
		tabLabel: string;
		tabIcon: IconName;
		restoreHint?: MessageKey;
		finalText?: MessageKey;
		action?: Snippet;
		/** The content; receives whether it is the visible tab. */
		children: Snippet<[boolean]>;
	} = $props();

	let dragging = $state(false);
	let tab = $state('content');
	let answer = $state('');
	const tabClass =
		'inline-flex items-center gap-2 -mb-px border-b-2 border-transparent px-1 py-3.5 text-lead font-semibold text-muted hover:text-ink aria-selected:text-link aria-selected:border-link @max-[28rem]:text-label';
	const backTarget = $derived(resolve('/(app)/entry/[id]/restore', { id: entry.id }));

	function restore(reply: string): void {
		void goto(backTarget, { state: { answer: reply } });
	}

	/** File selected in the dialog or dropped onto the window. */
	function restoreFile(file: Selection): void {
		if (way !== 'restore' || tab !== 'restore' || !sidecarGate.mayUpload) return;
		void goto(backTarget, { state: { file } });
	}

	async function selectFile(): Promise<void> {
		try {
			const file = await selectFiles(false, t('restore.file.dialog'), t('dropzone.dialog.filter'));
			if (file) restoreFile(file);
		} catch {
			toast.error(t('restore.file.error.otherwise'));
		}
	}

	// File drops on the content tab must never initiate a restoration.
	$effect(() => {
		if (way !== 'restore' || tab !== 'restore' || !sidecarGate.mayUpload || !isTauri()) return;
		const unlisten = listenDropzone({
			ziehen: (active) => (dragging = active),
			abgelegt: restoreFile
		});
		return () => {
			dragging = false;
			void unlisten.then((stop) => stop());
		};
	});
</script>

<section
	aria-labelledby="saved-title"
	class="@container mx-auto max-w-[976px] px-8 pt-11 pb-10 short:pt-6"
>
	<HistoryBackLink fallback class="min-h-6 text-ui text-muted hover:text-ink" />
	<header class="mt-5.5 mb-6 flex items-center gap-4 short:my-4">
		<span
			aria-hidden="true"
			class="inline-flex size-12.5 shrink-0 items-center justify-center rounded-full border border-green-2 bg-green-1 text-green-ink"
		>
			<Icon name="haken" size={27} strokeWidth={2.5} />
		</span>
		<div class="min-w-0">
			<h1
				id="saved-title"
				class="text-[30px] leading-tight font-semibold tracking-[-0.03em] @max-[35rem]:text-heading"
			>
				{title}
			</h1>
			<p class="mt-1 text-muted">
				{#if time}<time datetime={time}>{subtitle}</time>{:else}{subtitle}{/if}
			</p>
		</div>
		{@render action?.()}
	</header>

	{#if way === 'restore'}
		<Tabs.Root bind:value={tab}>
			<Tabs.List
				aria-label={title}
				class="mb-6 flex gap-7 border-b border-line @max-[32rem]:gap-3 short:mb-4.5"
			>
				<Tabs.Trigger value="content" class={tabClass}
					><Icon name={tabIcon} size={18} />{tabLabel}</Tabs.Trigger
				>
				<Tabs.Trigger value="restore" class={tabClass}
					><Icon name="restoreReply" size={18} />{t('saved.restoreTab')}</Tabs.Trigger
				>
			</Tabs.List>
			<Tabs.Content value="content">{@render children(tab === 'content')}</Tabs.Content>
			<Tabs.Content value="restore">
				{#if tab === 'restore'}
					<RestoreCard
						bind:answer
						hint={restoreHint}
						locked={!sidecarGate.mayRead}
						fileLocked={!sidecarGate.mayUpload}
						{dragging}
						onrestore={restore}
						onpickfile={selectFile}
					/>
				{/if}
			</Tabs.Content>
		</Tabs.Root>
	{:else}
		{@render children(true)}
		{#if way}
			<Card as="section" radius="xl" gap="lg" class="mt-5 flex-row gap-3.5" aria-labelledby="final">
				<span
					aria-hidden="true"
					class="inline-flex size-9 shrink-0 items-center justify-center rounded-full bg-chip text-muted"
				>
					<Icon name={way === 'level3' ? 'lockFull' : 'lock'} size={17} />
				</span>
				<div class="flex flex-col gap-1">
					<h2 id="final" class="text-title font-semibold">
						{t(way === 'level3' ? 'final.level3.title' : 'final.irreversible.title')}
					</h2>
					<p class="text-pretty text-muted">
						{t(way === 'level3' ? 'final.level3.text' : finalText)}
					</p>
				</div>
			</Card>
		{/if}
	{/if}
</section>

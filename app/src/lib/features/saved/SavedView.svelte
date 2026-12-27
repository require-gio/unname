<script lang="ts">
	import { Tabs } from 'bits-ui';
	import HistoryBackLink from '#lib/features/history/HistoryBackLink.svelte';
	import { isTauri } from '@tauri-apps/api/core';
	import { goto } from '$app/navigation';
	import { resolve } from '$app/paths';
	import { toast } from 'svelte-sonner';
	import { timePoint } from '#lib/format.js';
	import { rejectionText } from '#lib/inputs/rejection.js';
	import { entryReport, entryReportAsText } from '#lib/export/entry-report.js';
	import {
		reportFileName,
		savedNum,
		methodText,
		partlySaved,
		folderShort,
		returnPath,
		sinceTheSaveChanged,
		savings,
		type Saving
	} from '#lib/saved/saved.js';
	import { fetchEntryReport } from '#lib/sidecar/api-v2.js';
	import { listenDropzone, selectFiles, type Selection } from '#lib/sidecar/inputs.js';
	import type { Entry } from '#lib/sidecar/api.gen.js';
	import { sidecarGate } from '#lib/sidecar/gate.svelte.js';
	import { saveTextFile } from '#lib/sidecar/save.js';
	import { entryViewModel } from '#lib/state/entry.svelte.js';
	import { i18n, t } from '#lib/state/i18n.svelte.js';
	import Button from '#lib/ui/Button.svelte';
	import Card from '#lib/ui/Card.svelte';
	import Icon from '#lib/ui/Icon.svelte';
	import { coachmark } from '#lib/ui/coachmark.svelte.js';
	import RestoreCard from './RestoreCard.svelte';
	import { openSavedFolder } from './open-folder.js';
	import SavedFiles from './SavedFiles.svelte';

	let { entry }: { entry: Entry } = $props();

	const view = entryViewModel;
	const all = $derived(savings(entry));
	const last = $derived(all[0] ?? null);
	const earlier = $derived(all.slice(1));
	const num = $derived(last ? savedNum(last) : 0);
	const mode = $derived(returnPath(entry));
	const changed = $derived(sinceTheSaveChanged(entry));
	const partly = $derived(partlySaved(entry));
	const count = $derived(
		partly ? t('history.status.partlySaved', partly) : t('saved.title', { n: num })
	);
	const savedAt = $derived.by(() => {
		if (!last?.time || !num) return count;
		const date = new Date(last.time);
		if (!Number.isFinite(date.valueOf())) return count;
		const locale = i18n.language === 'de' ? 'de-AT' : 'en-GB';
		const files = partly ? t('historyList.filesOf', partly) : t('historyList.files', { n: num });
		const time = date.toLocaleTimeString(locale, { hour: '2-digit', minute: '2-digit' });
		if (date.toDateString() === new Date().toDateString()) return t('saved.today', { files, time });
		const day = date.toLocaleDateString(locale, {
			day: 'numeric',
			month: 'short',
			year: 'numeric'
		});
		return t('saved.on', { files, day, time });
	});
	let reportRunning = $state<string | null>(null);
	let editing = $state(false);
	let dragging = $state(false);
	let tab = $state('files');
	let answer = $state('');
	const tabClass =
		'inline-flex items-center gap-2 -mb-px border-b-2 border-transparent px-1 py-3.5 text-lead font-semibold text-muted hover:text-ink aria-selected:text-link aria-selected:border-link @max-[28rem]:text-label';
	const reviewTarget = $derived(resolve('/(app)/entry/[id]/review', { id: entry.id }));

	async function editAgain(): Promise<void> {
		if (editing) return;
		editing = true;
		try {
			if (view.filesNeedingOriginal.length > 0) {
				const result = await view.reimportOriginals(t('saved.dialog.originals'));
				if (result) {
					if (result.replaced.length > 0) {
						toast(t('saved.newImported', { n: result.replaced.length }));
					}
					const missing = [...result.missing, ...result.failed];
					if (missing.length > 0) {
						toast.error(t('saved.missing', { n: missing.length, names: missing.join(', ') }));
					}
				}
			}
			await goto(reviewTarget);
		} catch {
			toast.error(t('saved.newImportError'));
		} finally {
			editing = false;
		}
	}

	/** Key for the current run: the saving, otherwise the last. */
	const reportKey = (saving: Saving | null) => saving?.id ?? 'last';

	async function saveReport(saving: Saving | null = last): Promise<void> {
		const connection = sidecarGate.connection;
		if (!connection || reportRunning) return;
		reportRunning = reportKey(saving);
		try {
			const facts = await fetchEntryReport(connection, entry.id, saving?.id ?? undefined);
			const text = entryReportAsText(entryReport(facts, t, (iso) => timePoint(new Date(iso))));
			const path = await saveTextFile(t('saved.report.title'), reportFileName(entry, t), text);
			if (path) toast(t('saved.report.ok'));
		} catch {
			toast.error(t('saved.report.error'));
		} finally {
			reportRunning = null;
		}
	}

	function savingMeta(saving: Saving): string {
		const parts = [
			saving.time ? timePoint(new Date(saving.time)) : null,
			methodText(saving.masking, t),
			t('historyList.files', { n: savedNum(saving) })
		];
		return parts.filter((part) => part !== null).join(', ');
	}

	const backTarget = $derived(resolve('/(app)/entry/[id]/restore', { id: entry.id }));

	function restore(reply: string): void {
		void goto(backTarget, { state: { answer: reply } });
	}

	/** File selected in the dialog or dropped onto the window. */
	function restoreFile(file: Selection): void {
		if (mode !== 'restore' || tab !== 'restore' || !sidecarGate.mayUpload) return;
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

	// File drops on the reviewed files tab must never initiate a restoration.
	$effect(() => {
		if (mode !== 'restore' || tab !== 'restore' || !sidecarGate.mayUpload || !isTauri()) return;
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

{#snippet files()}
	{#if changed}
		<p
			role="note"
			class="mb-4 flex items-start gap-2 rounded-md border border-amber-line bg-amber-1 px-4 py-3 text-label text-amber-ink"
		>
			<Icon name="info" size={15} class="mt-0.5 shrink-0" />
			<span
				><span class="block font-semibold">{t('saved.sinceSaving')}</span>
				{t('saved.sinceSaving.text')}</span
			>
		</p>
	{/if}
	{#if last}
		<SavedFiles
			{entry}
			saving={last}
			reportBusy={reportRunning === reportKey(last)}
			onreport={() => saveReport()}
			showHelp={tab === 'files'}
		/>
		{#if last.notSaved.length > 0}
			<section
				aria-labelledby="not-saved"
				class="mt-5 rounded-xl border border-amber-line bg-amber-1 px-6 py-5 text-amber-ink @max-[42rem]:px-4"
			>
				<h2 id="not-saved" class="text-title font-semibold">{t('saved.notSaved')}</h2>
				<p class="mt-0.5 text-label">{t('saved.notSaved.text')}</p>
				<ul class="mt-3 flex flex-col gap-2">
					{#each last.notSaved as file, index (index)}
						<li class="flex flex-col">
							<span class="font-semibold wrap-anywhere">{file.name}</span>
							<span class="text-label">{rejectionText(file.code, t)}</span>
						</li>
					{/each}
				</ul>
			</section>
		{/if}
	{/if}

	{#if earlier.length > 0}
		<details class="group mt-5 short:mt-3">
			<summary
				id="saved-earlier"
				class="inline-flex cursor-pointer list-none items-center gap-2 rounded-sm py-1.5 font-medium text-muted hover:text-ink [&::-webkit-details-marker]:hidden"
			>
				<Icon name="history" size={17} />{t('saved.earlier')}<Icon
					name="aufklappen"
					size={14}
					class="group-open:rotate-180"
				/>
			</summary>
			<section aria-labelledby="saved-earlier">
				<ul class="flex flex-col border-t border-line-soft">
					{#each earlier as saving (saving.id)}
						<li
							class="flex flex-wrap items-center justify-between gap-x-4 gap-y-1.5 border-b border-line-soft py-3 last:border-b-0"
						>
							<div class="flex min-w-0 flex-col gap-0.5">
								<span class="text-ui text-ink">{savingMeta(saving)}</span>
								{#if saving.folder}
									<span class="truncate font-mono text-caption text-muted" title={saving.folder}
										>{folderShort(saving.folder)}</span
									>
								{/if}
							</div>
							<div class="flex flex-wrap gap-2">
								{#if saving.folder}
									<Button
										variant="link"
										size="sm"
										icon="folder"
										onclick={() => openSavedFolder(saving.folder)}
									>
										{t('saved.openFolder.short')}
									</Button>
								{/if}
								<Button
									variant="link"
									size="sm"
									busy={reportRunning === reportKey(saving)}
									disabled={!sidecarGate.mayRead}
									onclick={() => saveReport(saving)}
								>
									{t('saved.report.short')}
								</Button>
							</div>
						</li>
					{/each}
				</ul>
			</section>
		</details>
	{/if}
{/snippet}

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
				{t('saved.complete')}
			</h1>
			<p class="mt-1 text-muted">
				{#if last?.time}<time datetime={last.time}>{savedAt}</time>{:else}{count}{/if}
			</p>
		</div>
		<div class="ml-auto" {@attach coachmark(1, 'help.saved.originals')}>
			<Button
				size="sm"
				icon="rename"
				class="h-8.5 border-line bg-transparent text-ui text-ink-2"
				busy={editing || view.rereads}
				onclick={editAgain}
			>
				{t('saved.again')}
			</Button>
		</div>
	</header>

	{#if mode === 'restore'}
		<Tabs.Root bind:value={tab}>
			<Tabs.List
				aria-label={t('saved.complete')}
				class="mb-6 flex gap-7 border-b border-line @max-[32rem]:gap-3 short:mb-4.5"
			>
				<Tabs.Trigger value="files" class={tabClass}
					><Icon name="files" size={18} />{t('saved.filesTab')}</Tabs.Trigger
				>
				<Tabs.Trigger value="restore" class={tabClass}
					><Icon name="restoreReply" size={18} />{t('saved.restoreTab')}</Tabs.Trigger
				>
			</Tabs.List>
			<Tabs.Content value="files">{@render files()}</Tabs.Content>
			<Tabs.Content value="restore">
				{#if tab === 'restore'}
					<RestoreCard
						bind:answer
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
		{@render files()}
		<Card as="section" radius="xl" gap="lg" class="mt-5 flex-row gap-3.5" aria-labelledby="final">
			<span
				aria-hidden="true"
				class="inline-flex size-9 shrink-0 items-center justify-center rounded-full bg-chip text-muted"
			>
				<Icon name={mode === 'level3' ? 'lockFull' : 'lock'} size={17} />
			</span>
			<div class="flex flex-col gap-1">
				<h2 id="final" class="text-title font-semibold">
					{t(mode === 'level3' ? 'final.level3.title' : 'final.irreversible.title')}
				</h2>
				<p class="text-pretty text-muted">
					{t(mode === 'level3' ? 'final.level3.text' : 'final.irreversible.text')}
				</p>
			</div>
		</Card>
	{/if}
</section>

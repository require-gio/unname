<script lang="ts">
	import { resolve } from '$app/paths';
	import { SvelteSet } from 'svelte/reactivity';
	import { toast } from 'svelte-sonner';
	import {
		lineFacts,
		methodText,
		savedLines,
		type Saving,
		type SavedLine
	} from '#lib/saved/saved.js';
	import { copyMaskedText, downloadMaskedFiles, openMaskedFile } from '#lib/sidecar/save.js';
	import type { Entry } from '#lib/sidecar/api.gen.js';
	import type { Label } from '#lib/sidecar/result-policy.js';
	import { sidecarGate } from '#lib/sidecar/gate.svelte.js';
	import { t } from '#lib/state/i18n.svelte.js';
	import Button from '#lib/ui/Button.svelte';
	import Card from '#lib/ui/Card.svelte';
	import Icon from '#lib/ui/Icon.svelte';
	import IconButton from '#lib/ui/IconButton.svelte';
	import MaskLabel from '#lib/ui/MaskLabel.svelte';
	import Spinner from '#lib/ui/Spinner.svelte';
	import { coachmark } from '#lib/ui/coachmark.svelte.js';
	import { cn } from '#lib/utils.js';
	import SavedFileIcon from './SavedFileIcon.svelte';
	import SavedFolder from './SavedFolder.svelte';
	import { openSavedFolder } from './open-folder.js';

	let {
		entry,
		saving,
		stated,
		reportBusy,
		onreport,
		showHelp
	}: {
		entry: Entry;
		saving: Saving;
		/** What the view already says about all files; a file only names a different label. */
		stated: Label;
		reportBusy: boolean;
		onreport: () => void;
		showHelp: boolean;
	} = $props();

	const lines = $derived(savedLines(saving, t, entry));
	const copies = $derived(lines.filter((line) => !line.unchanged));
	const batch = $derived(copies.length > 1);
	const canDownload = $derived(copies.length > 0 && copies.every((line) => line.canAccess));
	const editByFile = $derived(lines.length > 1 || (entry.files?.length ?? 0) > 1);
	const opened = new SvelteSet<string>();
	const listId = $props.id();
	const codes = $derived(
		copies.length > 0 &&
			saving.masking.style === 'codes' &&
			copies.every((line) => line.label === 'reversible' && !line.inventedNames)
	);
	const row =
		'flex min-w-0 flex-1 items-center gap-3.5 py-4.25 text-left short:py-3.25 @max-[42rem]:gap-2.5';
	const status = $derived.by(() => {
		if (!copies.length) return t('masking.places', { n: 0 });
		return codes ? t('saved.withCodes') : methodText(saving.masking, t);
	});
	type Action = 'open' | 'copy' | 'download';
	const errors = {
		open: 'saved.openError',
		copy: 'saved.copyError',
		download: 'saved.downloadError'
	} as const;
	let pending = $state<{ action: Action; id: string | null } | null>(null);
	const locked = $derived(!sidecarGate.mayRead || pending !== null);
	const downloadLocked = $derived(locked || !sidecarGate.mayExport);

	async function access(action: Action, id: string | null) {
		if (action === 'download' ? downloadLocked : locked) return;
		pending = { action, id };
		try {
			if (action === 'open' && id) {
				await openMaskedFile(entry.id, saving.id, id);
			} else if (action === 'copy' && id) {
				await copyMaskedText(entry.id, saving.id, id);
				toast(t('saved.textCopied'));
			} else if (action === 'download') {
				const name = await downloadMaskedFiles(entry.id, saving.id, id, t('save.tag'));
				toast(t('saved.downloaded', { name }));
			}
		} catch (error) {
			if (error === 'changed') toast.error(t('saved.fileChanged'));
			else if (error === 'cloud') toast(t('restore.file.error.cloud'));
			else if (error === 'unavailable') toast.error(t('saved.unavailable'));
			else toast.error(t(errors[action]));
		} finally {
			pending = null;
		}
	}
</script>

{#snippet fileContent(line: SavedLine)}
	<SavedFileIcon name={line.name} />
	<span class="flex min-w-0 flex-col items-start gap-0.5">
		<span
			class="text-lead font-semibold wrap-anywhere group-hover:text-link group-hover:underline group-hover:underline-offset-3"
		>
			{line.name}{#if line.canAccess}<Icon
					name="openFile"
					size={15}
					strokeWidth={1.6}
					class="ml-1 inline align-middle text-subtle group-hover:text-link"
				/>{/if}
		</span>
		{#if line.unchanged}
			<span class="text-label text-muted">{t('saved.unchanged')}</span>
		{/if}
		{#if !line.unchanged && !line.canAccess}
			<span class="text-label text-amber-ink-2">{t('saved.unavailable')}</span>
		{/if}
	</span>
{/snippet}

{#snippet details(line: SavedLine)}
	<dl
		id="{listId}-{line.id}"
		class="flex flex-wrap gap-x-10 gap-y-3 pb-4.5 pl-9 motion-safe:animate-in motion-safe:fade-in-0 motion-safe:slide-in-from-top-1 @max-[42rem]:gap-x-6 @max-[42rem]:pl-8"
	>
		{#each lineFacts(line, t) as fact (fact.label)}
			<div class="flex flex-col gap-0.5">
				<dt class="text-caption text-subtle">{fact.label}</dt>
				{#each fact.values as value (value)}
					<dd class="text-label text-ink-2 first-letter:uppercase">{value}</dd>
				{/each}
			</div>
		{/each}
		{#if line.label && line.label !== stated}
			<div class="flex flex-col gap-0.5">
				<dt class="text-caption text-subtle">{t('saved.fact.label')}</dt>
				<dd><MaskLabel label={line.label} inventedNames={line.inventedNames} /></dd>
			</div>
		{/if}
	</dl>
{/snippet}

<Card radius="xl" gap="none" class="@container shadow-1">
	{#if saving.folder || copies.length}
		<header
			class="flex items-center justify-between gap-4 border-b border-line px-6 py-4 @max-[42rem]:flex-col @max-[42rem]:items-start @max-[42rem]:px-4 short:py-3.5"
		>
			{#if saving.folder}<SavedFolder folder={saving.folder} />{/if}
			<div
				class="flex shrink-0 flex-wrap gap-2.5 @max-[42rem]:w-full @max-[42rem]:[&>button]:grow"
				{@attach showHelp ? coachmark(2, 'saved.downloadHelp') : undefined}
			>
				{#if saving.folder}
					<Button
						variant="primary"
						icon="openFolder"
						class="h-9.5 text-ui"
						onclick={() => openSavedFolder(saving.folder)}
					>
						{t('saved.openFolder')}
					</Button>
				{/if}
				{#if copies.length}
					{@const target = batch ? null : copies[0].id}
					<Button
						icon="save"
						class="h-9.5 text-ui font-semibold"
						disabled={downloadLocked || !canDownload}
						busy={pending?.action === 'download' && pending.id === target}
						title={!canDownload
							? t('saved.unavailable')
							: batch
								? t('saved.downloadZip')
								: t('saved.downloadFile', { name: copies[0].name })}
						onclick={() => access('download', target)}
					>
						{t(batch ? 'saved.downloadAll' : 'saved.download')}
					</Button>
				{/if}
			</div>
		</header>
	{/if}
	<ul
		aria-label={t('saved.list')}
		class="mx-6 divide-y divide-line @max-[42rem]:mx-4"
		{@attach showHelp ? coachmark(3, 'saved.fileHelp', { page: 'top' }) : undefined}
	>
		{#each lines as line (line.id)}
			{@const open = opened.has(line.id)}
			<li>
				<div class="group/row flex items-center gap-3 @max-[42rem]:gap-1.5">
					{#if line.canAccess}
						<button
							type="button"
							class={cn(row, 'group rounded-sm enabled:cursor-pointer disabled:cursor-wait')}
							disabled={locked}
							title={t('saved.openFile', { name: line.name })}
							aria-busy={pending?.action === 'open' && pending.id === line.id}
							onclick={() => access('open', line.id)}
						>
							{@render fileContent(line)}
						</button>
					{:else}
						<div class={row}>{@render fileContent(line)}</div>
					{/if}
					{#if editByFile && line.number > 0}
						<IconButton
							href={`${resolve('/(app)/entry/[id]/review', { id: entry.id })}?file=${line.number}`}
							label={t('common.edit')}
							icon="rename"
							iconSize={16}
							size="sm"
							class="pointer-fine:opacity-0 pointer-fine:group-hover/row:opacity-100 pointer-fine:focus-visible:opacity-100"
						/>
					{/if}
					{#if pending?.action === 'open' && pending.id === line.id}
						<Spinner size={18} />
					{/if}
					{#if line.canAccess && !/\.(png|jpe?g)$/i.test(line.name)}
						<Button
							icon="copy"
							class="size-9 px-0 text-ink-2 hover:text-link"
							disabled={locked}
							busy={pending?.action === 'copy' && pending.id === line.id}
							aria-label={t('saved.copyText', { name: line.name })}
							title={t('saved.copyText', { name: line.name })}
							onclick={() => access('copy', line.id)}
						/>
					{/if}
					{#if batch && line.canAccess}
						<Button
							icon="save"
							class="size-9 px-0 text-ink-2 hover:text-link"
							disabled={downloadLocked}
							busy={pending?.action === 'download' && pending.id === line.id}
							aria-label={t('saved.downloadFile', { name: line.name })}
							title={t('saved.downloadFile', { name: line.name })}
							onclick={() => access('download', line.id)}
						/>
					{/if}
					{#if lineFacts(line, t).length}
						<IconButton
							label={t('saved.details', { name: line.name })}
							icon="aufklappen"
							iconSize={17}
							size="sm"
							class="aria-expanded:[&>svg]:rotate-180 motion-safe:[&>svg]:transition-transform"
							aria-expanded={open}
							aria-controls={open ? `${listId}-${line.id}` : undefined}
							onclick={() => (open ? opened.delete(line.id) : opened.add(line.id))}
						/>
					{/if}
				</div>
				{#if open}{@render details(line)}{/if}
			</li>
		{/each}
	</ul>
	<footer
		class="flex flex-wrap items-center justify-between gap-x-5 gap-y-2 rounded-b-xl border-t border-line bg-surface-2 px-6 py-4 text-ui @max-[42rem]:px-4"
	>
		<span class="flex min-w-0 items-center gap-2 text-ink-2">
			<Icon name="badge" size={18} class="text-link" />
			{status}
		</span>
		<Button
			variant="link"
			size="sm"
			class="text-ui"
			icon="document"
			busy={reportBusy}
			disabled={!sidecarGate.mayRead}
			onclick={onreport}>{t('saved.report')}</Button
		>
	</footer>
</Card>

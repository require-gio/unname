<script lang="ts">
	import { isTauri } from '@tauri-apps/api/core';
	import { toast } from 'svelte-sonner';
	import type { MessageKey } from '#lib/i18n/translate.js';
	import { readClipboard } from '#lib/sidecar/inputs.js';
	import { t } from '#lib/state/i18n.svelte.js';
	import Button from '#lib/ui/Button.svelte';
	import Card from '#lib/ui/Card.svelte';
	import DropZone from '#lib/ui/DropZone.svelte';
	import Popover from '#lib/ui/Popover.svelte';
	import Textarea from '#lib/ui/Textarea.svelte';
	import { coachmark } from '#lib/ui/coachmark.svelte.js';

	let {
		locked = false,
		fileLocked = false,
		dragging = false,
		answer = $bindable(''),
		hint = 'returnPath.description',
		onrestore,
		onpickfile
	}: {
		locked?: boolean;
		fileLocked?: boolean;
		dragging?: boolean;
		answer?: string;
		hint?: MessageKey;
		onrestore: (answer: string) => void;
		onpickfile: () => void;
	} = $props();

	const fieldId = $props.id();

	let reads = $state(false);

	async function insert(): Promise<void> {
		if (reads) return;
		reads = true;
		try {
			const text = isTauri() ? await readClipboard() : await navigator.clipboard.readText();
			if (text?.trim()) answer = text;
			else toast(t('returnPath.empty'));
		} catch {
			toast(t('returnPath.empty'));
		} finally {
			reads = false;
		}
	}
</script>

<Card as="section" radius="xl" gap="lg" aria-labelledby="{fieldId}-title">
	<div>
		<h2 id="{fieldId}-title" class="text-heading font-semibold tracking-[-0.015em]">
			{t('returnPath.title')}
		</h2>
		<p class="mt-1 text-muted">{t(hint)}</p>
	</div>
	<div {@attach coachmark(2, 'help.saved.answer', { page: 'right' })}>
		<label for={fieldId} class="mb-2 block font-medium">{t('returnPath.input')}</label>
		<Textarea
			id={fieldId}
			bind:value={answer}
			font="codes"
			spellcheck={false}
			placeholder={t('returnPath.placeholder')}
			class="h-44 resize-y bg-bg short:h-36"
		/>
	</div>
	<DropZone
		variant="inline"
		text={t('returnPath.file')}
		button={t('returnPath.selectFile')}
		active={dragging}
		locked={fileLocked ? t('dropzone.locked') : undefined}
		onfiles={onpickfile}
	/>
	<div
		class="flex flex-wrap items-center justify-end gap-2"
		{@attach coachmark(3, 'help.restore.storage', { page: 'top' })}
	>
		<Popover label={t('returnPath.example')} page="top">
			{#snippet trigger(props)}
				<Button {...props} class="mr-auto" variant="link">{t('returnPath.example')}</Button>
			{/snippet}
			<p class="text-muted">{t('returnPath.exampleReply', { name: '<<PERSON_ba903855>>' })}</p>
			<p>{t('returnPath.exampleReply', { name: t('start.example.name') })}</p>
		</Popover>
		<Button variant="secondary" size="md" icon="insert" busy={reads} onclick={insert}>
			{t('returnPath.insert')}
		</Button>
		<Button
			variant="primary"
			size="md"
			iconRight="next"
			disabled={locked || answer.trim() === ''}
			onclick={() => onrestore(answer)}
		>
			{t('returnPath.go')}
		</Button>
	</div>
</Card>

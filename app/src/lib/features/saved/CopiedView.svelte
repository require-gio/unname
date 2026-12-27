<script lang="ts">
	import { toast } from 'svelte-sonner';
	import { copiedPath, copiedSegments, type Version } from '#lib/saved/copied.js';
	import { methodText, savedMoment } from '#lib/saved/saved.js';
	import { fetchCopiedText } from '#lib/sidecar/api-v2.js';
	import type { CopiedText, Entry } from '#lib/sidecar/api.gen.js';
	import { SidecarError } from '#lib/sidecar/client.js';
	import { sidecarGate } from '#lib/sidecar/gate.svelte.js';
	import { writeClipboard } from '#lib/sidecar/inputs.js';
	import { i18n, t } from '#lib/state/i18n.svelte.js';
	import Button from '#lib/ui/Button.svelte';
	import Card from '#lib/ui/Card.svelte';
	import Icon from '#lib/ui/Icon.svelte';
	import Segmented from '#lib/ui/Segmented.svelte';
	import SegmentText from '#lib/ui/SegmentText.svelte';
	import Spinner from '#lib/ui/Spinner.svelte';
	import { coachmark } from '#lib/ui/coachmark.svelte.js';
	import SavedFrame from './SavedFrame.svelte';

	/** A text copied in text mode: what was copied, the original, and the way back. */
	let { entry }: { entry: Entry } = $props();

	const id = $derived(entry.id);
	/** `undefined` while loading, `null` if the entry has no text (earlier versions). */
	let copy = $state.raw<CopiedText | null | undefined>(undefined);
	let failed = $state(false);
	let version = $state<Version>('masked');
	let copying = $state(false);

	$effect(() => {
		const connection = sidecarGate.connection;
		if (!connection) return;
		let active = true;
		fetchCopiedText(connection, id)
			.then((fresh) => {
				if (!active) return;
				copy = fresh;
				failed = false;
			})
			.catch((cause) => {
				if (!active) return;
				if (cause instanceof SidecarError && cause.status === 404) copy = null;
				else failed = true;
			});
		return () => {
			active = false;
		};
	});

	const moment = $derived(savedMoment(entry.created_at, i18n.language));
	const subtitle = $derived.by(() => {
		if (!moment) return entry.title;
		const { day, time } = moment;
		return day
			? t('copied.on', { title: entry.title, day, time })
			: t('copied.today', { title: entry.title, time });
	});
	const segments = $derived(copy ? copiedSegments(copy, version) : []);
	const codes = $derived(entry.masking.style === 'codes');
	const places = $derived.by(() => {
		const total = copy?.applied_findings?.length ?? 0;
		const masked = t('masking.places', { n: total });
		const n = copy?.masked_without_decision ?? 0;
		if (total && n >= total) return t('copied.allInDoubt', { n: total });
		return n ? t('copied.inDoubt', { places: masked, n }) : masked;
	});
	const versions = $derived([
		{ value: 'masked' as const, label: t('copied.masked') },
		{ value: 'original' as const, label: t('copied.original') }
	]);

	/** Always the masked version: the original must not end up in a chat by accident. */
	async function copyMasked(): Promise<void> {
		if (!copy || copying) return;
		copying = true;
		try {
			await writeClipboard(copy.text, 'masked');
			toast(t('saved.textCopied'));
		} catch {
			toast.error(t('text.clipboard.error'));
		} finally {
			copying = false;
		}
	}
</script>

<SavedFrame
	{entry}
	title={t('copied.complete')}
	time={entry.created_at}
	{subtitle}
	way={copiedPath(entry, copy ?? null)}
	tabLabel={t('copied.tab')}
	tabIcon="text"
	restoreHint="returnPath.description.text"
	finalText="final.irreversible.copied"
>
	{#snippet children(visible)}
		{#if copy}
			<Card radius="xl" gap="none" class="@container shadow-1">
				<header
					class="flex flex-wrap items-center justify-between gap-3 border-b border-line px-6 py-4 @max-[42rem]:px-4"
				>
					<div {@attach visible ? coachmark(1, 'help.copied.text') : undefined}>
						<Segmented options={versions} bind:value={version} label={t('copied.version')} />
					</div>
					<Button
						variant="primary"
						icon="copy"
						class="h-9.5 text-ui"
						busy={copying}
						onclick={copyMasked}
					>
						{t('copied.copy')}
					</Button>
				</header>
				<!-- A long text scrolls inside the card, so the keyboard has to reach it. -->
				<!-- svelte-ignore a11y_no_noninteractive_tabindex -->
				<div
					role="region"
					aria-label={t(version === 'masked' ? 'copied.masked' : 'copied.original')}
					tabindex="0"
					class="max-h-[max(14rem,calc(100dvh-31rem))] min-h-32 overflow-auto px-6 py-5 font-doc text-doc leading-[1.65] wrap-anywhere text-doc-ink @max-[42rem]:px-4"
				>
					<SegmentText {segments} peek={false} />
				</div>
				<footer
					class="flex flex-wrap items-center justify-between gap-x-5 gap-y-1 rounded-b-xl border-t border-line bg-surface-2 px-6 py-4 text-ui @max-[42rem]:px-4"
				>
					<span class="flex min-w-0 items-center gap-2 text-ink-2">
						<Icon name="badge" size={18} class="text-link" />
						{codes ? t('saved.withCodes') : methodText(entry.masking, t)}
					</span>
					<span class="text-muted">{places}</span>
				</footer>
			</Card>
		{:else if failed}
			<p role="alert" class="text-lead text-red-ink">{t('entry.error')}</p>
		{:else if copy === null}
			<Card tone="quiet" radius="xl" gap="lg">
				<p class="text-pretty text-muted">{t('copied.missing')}</p>
			</Card>
		{:else}
			<Spinner size={22} label={t('common.loads')} class="text-subtle" />
		{/if}
	{/snippet}
</SavedFrame>

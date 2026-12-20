<script lang="ts">
	import type { Snippet } from 'svelte';
	import { cn } from '#lib/utils.js';
	import type { CategoryId } from '#lib/masking/catalog.js';
	import { STILE, type Style } from '#lib/masking/rules.js';
	import type { Masking } from '#lib/state/masking.svelte.js';
	import { t } from '#lib/state/i18n.svelte.js';
	import type { MessageKey } from '#lib/i18n/translate.js';
	import Chip from './Chip.svelte';
	import Icon from './Icon.svelte';
	import Popover from './Popover.svelte';
	import OptionCards from './OptionCards.svelte';
	import Segmented from './Segmented.svelte';
	import Switch from './Switch.svelte';

	/**
	 * Method + "mask all" + categories — component for
	 * home (popover), review (toolbar) and settings.
	 *
	 * - `compact`: toggle with icon, switch box, optional replacement style
	 *   and chips for "personal data" and "circumstances", applicability note
	 *   with reference
	 * - `cards`: masking types as cards with examples,
	 *   always followed by chips and replacement style
	 *
	 * Rules live in `Maskierung`; this component only displays and forwards them.
	 */
	let {
		masking,
		variant = 'kompakt',
		categories = false,
		stile = false,
		count,
		replaced,
		additionalHelp,
		scope,
		reference,
		eyebrow = false,
		class: className
	}: {
		masking: Masking;
		variant?: 'kompakt' | 'cards';
		/** Show category chips (review menu; always in `cards`). */
		categories?: boolean;
		/** Allow choosing replacement style (review menu; always in `cards`). */
		stile?: boolean;
		/** Number of found items per category, shown on the chip. */
		count?: Partial<Record<CategoryId, number>>;
		/** "17 items masked" — displayed to the right of the chips. */
		replaced?: string;
		additionalHelp?: string;
		scope?: string;
		/** Reference links on the right footer: "More settings", "Change default". */
		reference?: Snippet;
		eyebrow?: boolean;
		class?: string;
	} = $props();

	const switchId = $props.id();

	const method = $derived(masking.method);
	const all = $derived(masking.all);

	const STYLE_TEXT: Record<Style, { title: MessageKey; text: MessageKey; example: string }> = {
		codes: {
			title: 'masking.style.codes',
			text: 'masking.style.codes.explanation',
			example: '<<PERSON_ba903855>>'
		},
		surrogates: {
			title: 'masking.style.surrogates',
			text: 'masking.style.surrogates.explanation',
			example: 'Petra Lang'
		},
		placeholder: {
			title: 'masking.style.placeholder',
			text: 'masking.style.placeholder.explanation',
			example: '[Name]'
		},
		mask: {
			title: 'masking.style.mask',
			text: 'masking.style.mask.explanation',
			example: '••••••'
		},
		remove: {
			title: 'masking.style.remove',
			text: 'masking.style.remove.explanation',
			example: '—'
		}
	};

	const methodsOptions = $derived(
		(['reversible', 'irreversible'] as const).map((value) => ({
			value,
			label: t(`masking.${value}`),
			subline: t(`masking.${value}.short`),
			icon: value === 'reversible' ? ('restore' as const) : ('lock' as const),
			title: t(`masking.${value}`),
			example:
				value === 'reversible' ? 'Sabine Hofer → <<PERSON_ba903855>>' : 'Sabine Hofer → [Name]'
		}))
	);

	const styleOptions = $derived(
		STILE[method].map((value) => ({
			value,
			title: t(STYLE_TEXT[value].title),
			text: t(STYLE_TEXT[value].text),
			example: STYLE_TEXT[value].example
		}))
	);
	const styleSegments = $derived(
		styleOptions.map((option) => ({
			value: option.value,
			label: option.title,
			example: option.example,
			title: `${option.example} (${option.text})`
		}))
	);
	const styleDescription = $derived(styleOptions.find((option) => option.value === masking.style));

	const person = $derived(masking.catalog.filter((k) => !k.circumstances));
	const circumstances = $derived(masking.catalog.filter((k) => k.circumstances));
</script>

{#snippet chip(category: (typeof masking.catalog)[number])}
	<Chip
		on={masking.categories.has(category.id)}
		locked={category.locked}
		num={count?.[category.id]}
		size={variant === 'cards' ? 'md' : 'sm'}
		onclick={() => masking.toggleCategory(category.id)}
	>
		{t(`category.${category.id}`)}{#if category.locked}<span class="font-normal"
				>{t('masking.always')}</span
			>{/if}
	</Chip>
{/snippet}

{#snippet chips()}
	<div class="flex flex-col gap-2">
		<div class="flex items-baseline justify-between gap-2">
			<span class="text-fine font-semibold tracking-[0.04em] text-muted uppercase"
				>{t('masking.whatGetsMasked')}</span
			>
			{#if replaced}<span class="text-caption text-subtle">{replaced}</span>{/if}
		</div>
		<div role="group" aria-label={t('masking.personDetails')} class="flex flex-wrap gap-1.5">
			{#each person as category (category.id)}{@render chip(category)}{/each}
		</div>
		<div
			role="group"
			aria-label={t('masking.circumstances')}
			class="flex flex-wrap items-center gap-1.5"
		>
			<span class="mr-0.5 text-caption text-subtle">{t('masking.circumstances.label')}</span>
			{#each circumstances as category (category.id)}{@render chip(category)}{/each}
		</div>
	</div>
{/snippet}

{#snippet allBox(large: boolean)}
	<div
		class={cn(
			'flex items-center gap-3 border',
			large ? 'gap-3.5 rounded-lg border-[1.5px] px-4 py-3.5' : 'rounded-lg px-3.5 py-3',
			all
				? 'border-tint-line bg-tint-1'
				: large
					? 'border-line bg-surface'
					: 'border-line bg-surface-2'
		)}
	>
		<span
			aria-hidden="true"
			class={cn(
				'inline-flex shrink-0 items-center justify-center rounded-full',
				large ? 'size-8.5' : 'size-7.5',
				all ? 'bg-ink text-on-ink' : 'bg-chip text-muted'
			)}
		>
			<Icon name="lockFull" size={large ? 16 : 14} />
		</span>
		<span class="flex min-w-0 flex-1 flex-col gap-0.5">
			<span id={switchId} class={cn('font-semibold', large && 'text-lead')}>{t('masking.all')}</span
			>
			<span class={cn('text-pretty text-muted', large ? 'text-label' : 'text-meta')}
				>{t(all ? 'masking.all.on' : 'masking.all.from')}</span
			>
		</span>
		<Switch
			checked={all}
			labelledby={switchId}
			size={large ? 'md' : 'sm'}
			oncheckedchange={() => masking.toggleAll()}
		/>
	</div>
{/snippet}

<div class={cn('flex flex-col', variant === 'cards' ? 'gap-5' : 'gap-4', className)}>
	<div class="flex items-center justify-between gap-2">
		<span class="text-fine font-semibold tracking-[0.04em] text-muted uppercase">
			{t(eyebrow ? 'masking.title' : 'masking.kind')}
		</span>
		<Popover label={t('masking.kind')} alignment="end" dismissOnClick class="w-72">
			{#snippet trigger(props)}
				<button
					{...props}
					type="button"
					aria-label={t('masking.help')}
					class="inline-flex size-7 items-center justify-center rounded-full border border-line-strong font-semibold text-muted hover:text-ink"
					>?</button
				>
			{/snippet}
			<div role="note" class="space-y-3 text-label">
				<p>{t('help.masking.methods')}</p>
				{#if additionalHelp}<p>{additionalHelp}</p>{/if}
			</div>
		</Popover>
	</div>
	{#if variant === 'kompakt'}
		<Segmented
			variant="map"
			label={t('masking.kind')}
			options={methodsOptions}
			value={method}
			onwechsel={(fresh) => masking.selectMethod(fresh)}
		/>
		{#if method === 'irreversible'}{@render allBox(false)}{/if}
		{#if stile}
			<div class="flex flex-col gap-2">
				<span class="text-fine font-semibold tracking-[0.04em] text-muted uppercase"
					>{t('masking.style.short')}</span
				>
				<Segmented
					size="sm"
					label={t('masking.style')}
					options={styleSegments}
					value={masking.style}
					onwechsel={(fresh) => masking.selectStyle(fresh)}
					class="self-start"
				/>
				{#if styleDescription}
					<p class="text-caption text-subtle">
						<span class="mr-2 rounded-sm bg-chip px-1.5 py-0.5 text-ink-2"
							>{styleDescription.example}</span
						>
						{styleDescription.text}
					</p>
				{/if}
			</div>
		{/if}
		{#if categories}{@render chips()}{/if}
		{#if scope || reference}
			<div
				class={cn(
					'flex items-center justify-end gap-2 text-caption text-subtle',
					categories && 'border-t border-line-soft pt-3'
				)}
			>
				{#if scope}<span class="mr-auto">{scope}</span>{/if}
				{@render reference?.()}
			</div>
		{/if}
	{:else}
		<OptionCards
			label={t('masking.kind')}
			options={methodsOptions}
			value={method}
			standardMark
			onwechsel={(fresh) => masking.selectMethod(fresh)}
		/>
		{#if method === 'irreversible'}{@render allBox(true)}{/if}
		<div class="flex flex-col gap-2">
			<h4 class="text-body font-semibold">{t('masking.whatHappens')}</h4>
			<div class="flex flex-wrap gap-2">
				{#each masking.catalog as category (category.id)}{@render chip(category)}{/each}
			</div>
		</div>
		<div class="flex flex-col gap-2">
			<h4 class="text-body font-semibold">{t('masking.style')}</h4>
			<OptionCards
				layout="list"
				label={t('masking.style')}
				options={styleOptions}
				value={masking.style}
				onwechsel={(fresh) => masking.selectStyle(fresh)}
			/>
		</div>
	{/if}
</div>

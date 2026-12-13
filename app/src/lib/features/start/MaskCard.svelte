<script lang="ts">
	import Button from '#lib/ui/Button.svelte';
	import MaskingControl from '#lib/ui/MaskingControl.svelte';
	import Popover from '#lib/ui/Popover.svelte';
	import { coachmark } from '#lib/ui/coachmark.svelte.js';
	import { settings } from '#lib/state/settings.svelte.js';
	import { t } from '#lib/state/i18n.svelte.js';
	import { start } from '#lib/state/start.svelte.js';
	import MaskIllustration from './MaskIllustration.svelte';

	/**
	 * Card on the start page (Board "1 · New") showing what happens to
	 * "Sabine Hofer" and offering "Adjust masking" with reversible /
	 * irreversible options and "mask all". Illustration and text are
	 * configurable.
	 */
	const masking = start.masking;
	const titleId = $props.id();
	let open = $state(false);

	const title = $derived(
		masking.all
			? 'masking.all'
			: masking.method === 'reversible'
				? 'masking.reversible'
				: 'masking.irreversible'
	);
</script>

<section
	aria-labelledby={titleId}
	class="flex flex-wrap items-center gap-8 rounded-xl border border-line bg-surface px-9 py-6 short:gap-6 short:py-4"
>
	<MaskIllustration method={masking.method} all={masking.all} />
	<div class="flex min-w-0 flex-[1_1_300px] flex-col items-start gap-3 short:gap-2.5">
		<h2 id={titleId} class="text-heading font-semibold tracking-[-0.015em]">
			{t(title)}
		</h2>
		<span
			class="mt-1 inline-flex"
			{@attach coachmark(1, 'help.masking.methods', { page: 'right' })}
		>
			<Popover bind:open label={t('masking.adjust')} class="w-[440px]">
				{#snippet trigger(props)}
					<Button
						{...props}
						class="pr-5"
						icon="regler"
						iconRight={open ? 'zuklappen' : 'aufklappen'}
					>
						{t('masking.adjust')}
					</Button>
				{/snippet}
				<MaskingControl {masking} scope={t('masking.applies.new')}>
					{#snippet reference()}
						<Button
							variant="link"
							size="sm"
							onclick={() => {
								open = false;
								settings.open('masking');
							}}
						>
							{t('common.moreSettings')}
						</Button>
					{/snippet}
				</MaskingControl>
			</Popover>
		</span>
	</div>
</section>

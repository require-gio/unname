<script lang="ts">
	import { invoke } from '@tauri-apps/api/core';
	import { toast } from 'svelte-sonner';
	import { t } from '#lib/state/i18n.svelte.js';
	import { updates } from '#lib/state/updates.svelte.js';
	import Button from '#lib/ui/Button.svelte';
	import Icon from '#lib/ui/Icon.svelte';
	import license from '../../../../../LICENSE?raw';

	const steps = [
		['read', 'document'],
		['detect', 'search'],
		['review', 'rename'],
		['save', 'save']
	] as const;
	const topics = ['rules', 'models', 'vault'] as const;
	const methods = [
		[
			'reversible',
			'restore',
			'settings.masking.example.alias.name',
			'settings.masking.example.alias.place'
		],
		['irreversible', 'lock', 'settings.placeholder.PERSON', 'settings.placeholder.LOCATION']
	] as const;

	async function openPage(page: 'repository' | 'consulting') {
		try {
			await invoke('open_page', { page });
		} catch {
			toast.error(t('settings.about.openFailed'));
		}
	}
</script>

{#snippet example(name: string, place: string)}
	<p class="text-lead text-ink">
		<mark>{name}</mark>
		{t('settings.about.verb')} <mark>{place}</mark>.
	</p>
{/snippet}

<article
	class="@container flex max-w-190 flex-col gap-8 leading-relaxed text-pretty wrap-anywhere text-muted"
>
	<section>
		<h3>{t('settings.about.pii')}</h3>
		<p class="mt-2">{t('settings.about.definition')}</p>
	</section>

	<figure class="rounded-xl border border-line bg-surface-3 p-4 @lg:p-5">
		<figcaption class="mx-auto flex w-fit flex-col items-center gap-2 text-center">
			<span class="flex items-center gap-1.5 text-label font-medium">
				<Icon name="document" size={15} />{t('review.view.original')}
			</span>
			{@render example(t('start.example.name'), t('start.example.place'))}
		</figcaption>
		<div aria-hidden="true" class="mx-auto mt-2 h-3 w-px bg-tint-line"></div>
		<div
			aria-hidden="true"
			class="mx-auto hidden h-4 w-[calc(50%+0.5rem)] rounded-t-md border-x border-t border-tint-line @lg:block"
		></div>
		<div class="grid gap-4 @lg:grid-cols-2">
			{#each methods as [method, icon, name, place] (method)}
				<div class="flex flex-col gap-2 rounded-lg border border-line bg-surface p-4 shadow-1">
					<h4 class="flex items-center gap-2 text-lead font-semibold text-ink">
						<Icon name={icon} class="text-accent-fg" />{t(`masking.${method}`)}
					</h4>
					{@render example(t(name), t(place))}
					<p class="text-ui">{t(`settings.about.${method}`)}</p>
				</div>
			{/each}
		</div>
	</figure>

	<section>
		<h3>{t('settings.about.workflow')}</h3>
		<ol class="mt-5">
			{#each steps as [step, icon] (step)}
				<li class="relative flex items-start gap-4 pb-5 last:pb-0">
					<span
						class="relative z-10 grid size-9 shrink-0 place-items-center rounded-full border border-tint-line-soft bg-tint-1 text-accent-fg"
					>
						<Icon name={icon} size={17} />
					</span>
					<div>
						<h4 class="mb-1 font-semibold text-ink">{t(`settings.about.${step}`)}</h4>
						<p>{t(`settings.about.${step}.text`)}</p>
					</div>
				</li>
			{/each}
		</ol>
	</section>

	<section class="space-y-2 border-t border-line pt-6">
		<h3 class="flex items-center gap-2">
			<Icon name="badge" size={21} class="text-green-ink" />{t('settings.about.local')}
		</h3>
		<p>{t('settings.about.offline')}</p>
		<p>{t('settings.about.storage')}</p>
	</section>

	<section class="space-y-2 rounded-lg border border-amber-line bg-amber-1 p-5 text-amber-ink">
		<h3 class="flex items-center gap-2 text-amber-ink">
			<Icon name="warning" size={19} />{t('settings.about.warning')}
		</h3>
		<p>{t('settings.about.limits')}</p>
		<p class="font-semibold">{t('settings.about.responsibility')}</p>
	</section>

	<details class="group border-y border-line">
		<summary
			class="flex cursor-pointer list-none items-center justify-between gap-3 py-4 text-lead font-semibold text-ink"
		>
			{t('settings.about.technical')}
			<Icon name="aufklappen" class="group-open:rotate-180" />
		</summary>
		<dl class="pb-5">
			{#each topics as topic (topic)}
				<dt class="mt-4 mb-1 font-semibold text-ink first:mt-0">{t(`settings.about.${topic}`)}</dt>
				<dd>{t(`settings.about.${topic}.text`)}</dd>
			{/each}
		</dl>
	</details>

	<section class="space-y-2">
		<h3>{t('settings.about.project')}</h3>
		<p>{t('settings.about.project.text')}</p>
		<Button variant="link" iconRight="extern" onclick={() => openPage('repository')}>
			{t('settings.about.star')}
		</Button>
		<p>{t('settings.about.consulting.text')}</p>
		<Button variant="link" iconRight="extern" onclick={() => openPage('consulting')}>
			{t('settings.about.consulting')}
		</Button>
	</section>

	<section class="space-y-2">
		<h3>{t('settings.about.license')}</h3>
		<p>{t('settings.about.copyright')}</p>
		<p>{t('settings.about.license.terms')}</p>
		{#if updates.info}
			<Button variant="link" iconRight="extern" onclick={() => updates.releases('installed')}>
				{t('settings.about.source', { version: updates.info.version })}
			</Button>
		{/if}
		<details class="group">
			<summary class="flex cursor-pointer list-none items-center gap-2 py-2 font-medium text-ink">
				{t('settings.about.license.full')}
				<Icon name="aufklappen" class="group-open:rotate-180" />
			</summary>
			<pre class="font-mono text-label whitespace-pre-wrap select-text" lang="en">{license}</pre>
		</details>
	</section>
</article>

<style>
	h3 {
		font-size: var(--text-title);
		font-weight: 600;
		line-height: 1.3;
		color: var(--ink);
	}

	mark {
		display: inline-block;
		max-width: 100%;
		padding-inline: 0.3em;
		border-radius: var(--radius-xs);
		background: var(--tint-2);
		color: var(--tint-ink);
		font-weight: 550;
	}

	figcaption mark {
		background: var(--chip-strong);
		color: var(--ink);
	}

	li:not(:last-child)::before {
		content: '';
		position: absolute;
		inset: 0 auto 0 1.125rem;
		border-left: 1px solid var(--tint-line-soft);
	}

	summary::-webkit-details-marker {
		display: none;
	}
</style>

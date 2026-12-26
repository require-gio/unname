<script lang="ts">
	import { onMount } from 'svelte';
	import { page } from '$app/state';
	import { t } from '#lib/state/i18n.svelte.js';
	import { ui } from '#lib/state/ui.svelte.js';
	import { updates } from '#lib/state/updates.svelte.js';
	import ConfirmDialog from '#lib/ui/ConfirmDialog.svelte';
	import Dialog from '#lib/ui/Dialog.svelte';
	import IconButton from '#lib/ui/IconButton.svelte';
	import Spinner from '#lib/ui/Spinner.svelte';
	import UpdateButton from './UpdateButton.svelte';

	onMount(() => void updates.initialize());
</script>

{#if updates.info?.platform === 'macos'}
	<header
		data-tauri-drag-region
		class="sticky top-0 z-30 flex h-10 items-center gap-1 border-b border-line bg-side pl-20 select-none"
	>
		{#if page.route.id?.startsWith('/(app)')}
			<IconButton
				label={t(ui.sidebarVisible ? 'sidebar.collapse' : 'sidebar.expand')}
				icon="sidebar"
				size="sm"
				onclick={() => ui.toggleSidebar()}
			/>
			<UpdateButton placement="header" />
		{/if}
	</header>
{/if}

<ConfirmDialog
	bind:open={updates.confirmRestart}
	title={t('updates.confirm')}
	description={t('updates.unsaved')}
	confirm={t('updates.restart')}
	onconfirm={() => void updates.install()}
/>

{#if updates.phase === 'installing'}
	<Dialog bind:open={() => true, () => {}} title={t('updates.installing')} width="sm" withoutFrame>
		<div class="flex items-center gap-3 p-6 font-semibold" role="status">
			<Spinner />{t('updates.installing')}
		</div>
	</Dialog>
{/if}

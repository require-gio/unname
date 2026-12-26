<script lang="ts">
	import { Toaster } from 'svelte-sonner';
	import Icon from './Icon.svelte';
	import Spinner from './Spinner.svelte';

	const activity = 'border-blue-2 bg-blue-1 text-blue-ink';
</script>

<Toaster
	position="top-right"
	offset={{ top: 76, right: 18 }}
	gap={8}
	visibleToasts={3}
	toastOptions={{
		unstyled: true,
		classes: {
			toast:
				'flex w-[324px] max-w-full items-center gap-2 rounded-md border px-3 py-2 font-sans text-label shadow-float',
			default: activity,
			info: activity,
			loading: activity,
			success: 'border-green-2 bg-green-1 text-green-ink',
			warning: 'border-amber-line bg-amber-1 text-amber-ink',
			error: 'border-red-line bg-red-1 text-red-ink',
			title: 'font-semibold',
			description: 'mt-0.5 text-meta',
			icon: 'shrink-0 empty:hidden',
			actionButton:
				'ml-auto shrink-0 cursor-pointer rounded-sm bg-surface px-2 py-1 font-semibold text-link hover:underline',
			cancelButton: 'ml-auto rounded-sm px-2 py-1'
		}
	}}
>
	{#snippet loadingIcon()}<Spinner size={16} />{/snippet}
	{#snippet successIcon()}<Icon name="haken" size={16} />{/snippet}
	{#snippet errorIcon()}<Icon name="warning" size={16} />{/snippet}
	{#snippet infoIcon()}<Icon name="info" size={16} />{/snippet}
	{#snippet warningIcon()}<Icon name="warning" size={16} />{/snippet}
</Toaster>

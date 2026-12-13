<script lang="ts" generics="T extends string">
	import type { HTMLSelectAttributes } from 'svelte/elements';
	import { cn } from '#lib/utils.js';
	import Icon from './Icon.svelte';

	/**
	 * Native select list: OS provides keyboard, screen reader, and touch support,
	 * and the dropdown aligns correctly at the window edge.
	 */
	let {
		value = $bindable(),
		options,
		class: className,
		...rest
	}: {
		value: T;
		options: readonly { value: T; label: string }[];
		class?: string;
	} & Omit<HTMLSelectAttributes, 'class' | 'value'> = $props();
</script>

<span class="relative inline-grid min-w-0">
	<select
		bind:value
		{...rest}
		class={cn(
			'h-control-md w-full cursor-pointer appearance-none rounded-md border border-line-strong bg-surface pr-10 pl-3 font-sans text-body text-ink disabled:cursor-not-allowed disabled:opacity-55',
			className
		)}
	>
		{#each options as option (option.value)}
			<option value={option.value}>{option.label}</option>
		{/each}
	</select>
	<Icon
		name="aufklappen"
		size={16}
		class="pointer-events-none absolute top-1/2 right-3 -translate-y-1/2 text-muted"
	/>
</span>

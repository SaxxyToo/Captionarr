<script lang="ts">
	import type { Mark } from './words';

	// Every state has a shape of its own, so that none depends on its colour.
	let { mark }: { mark: Mark } = $props();
</script>

<svg class={mark} viewBox="0 0 16 16" width="16" height="16" aria-hidden="true">
	{#if mark === 'working'}
		<path d="M2 8h1.5M5 5v6M8 2.5v11M11 5v6M12.5 8H14" />
	{:else if mark === 'attention'}
		<path d="M8 1.8 14.6 13.6H1.4Z M8 6.2v3.4M8 11.4v.4" />
	{:else if mark === 'waiting'}
		<circle cx="8" cy="8" r="6" /><path d="M8 4.8V8l2.2 1.6" />
	{:else if mark === 'done'}
		<path d="M2.5 8.5 6.3 12.2 13.5 4" />
	{:else if mark === 'doubt'}
		<path d="M5.2 5.6a2.8 2.8 0 1 1 4 2.6c-.8.4-1.2.9-1.2 1.8M8 12.6v.4" />
	{:else}
		<circle cx="8" cy="8" r="5.6" stroke-dasharray="2.2 2.2" />
	{/if}
</svg>

<style>
	svg {
		flex: none;
		fill: none;
		stroke: currentColor;
		stroke-width: 1.7;
		stroke-linecap: round;
		stroke-linejoin: round;
	}
	.working {
		color: var(--accent);
	}
	.attention {
		color: var(--bad);
	}
	.doubt {
		color: var(--warn);
	}
	.done {
		color: var(--good);
	}
	.waiting,
	.new {
		color: var(--soft);
	}
</style>

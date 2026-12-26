<script lang="ts">
	import type { Item } from '../lib/api';
	import { live } from '../lib/live.svelte';
	import Mark from '../lib/Mark.svelte';
	import { episode, show, standing } from '../lib/words';

	const FILTERS = {
		all: 'All',
		attention: 'Needs you',
		busy: 'Working or waiting',
		done: 'Done'
	};
	let filter = $state<keyof typeof FILTERS>('all');
	let search = $state('');

	const fits = (item: Item) =>
		(filter === 'all' ||
			(filter === 'attention' && (item.state === 'attention' || item.open > 0)) ||
			(filter === 'busy' && (item.state === 'working' || item.state === 'waiting')) ||
			(filter === 'done' && item.state === 'idle' && item.subtitle)) &&
		show(item).toLowerCase().includes(search.trim().toLowerCase());
	const natural = new Intl.Collator('en', { numeric: true });
	const shows = $derived(
		[...Map.groupBy([...live.items.values()].filter(fits), show)]
			.map(([name, items]) => ({
				name,
				items: items.sort((a, b) => (a.season ?? 0) - (b.season ?? 0) || natural.compare(a.episode ?? '', b.episode ?? '') || a.id - b.id)
			}))
			.sort((a, b) => natural.compare(a.name, b.name))
	);
</script>

<h1 tabindex="-1">Library</h1>
<form role="search" onsubmit={(e) => e.preventDefault()}>
	<label>
		<span>Find a show</span>
		<input type="search" bind:value={search} autocomplete="off" />
	</label>
	<fieldset>
		<legend>Which ones</legend>
		{#each Object.entries(FILTERS) as [value, name] (value)}
			<label class="choice"><input type="radio" name="which" bind:group={filter} {value} /><span>{name}</span></label>
		{/each}
	</fieldset>
</form>

{#each shows as { name, items } (name)}
	<section aria-label={name}>
		<h2>{name}</h2>
		<ul class="rows panel">
			{#each items as item (item.id)}
				{const now = $derived(standing(item))}
				<li>
					<span class="episode">{episode(item, item.id)}</span>
					<span class="state"><Mark mark={now.mark} />
						{#if item.open || item.state === 'attention'}<a href="/review">{now.text}</a>{:else}{now.text}{/if}</span>
				</li>
			{/each}
		</ul>
	</section>
{:else}
	<p class="panel empty">
		{!live.loaded ? 'Reading the library' : live.items.size ? 'No episode fits this search.' : 'There are no episodes yet.'}
	</p>
{/each}

<style>
	form {
		display: flex;
		flex-wrap: wrap;
		align-items: end;
		gap: 1rem 1.5rem;
		margin: 1.25rem 0 2rem;
	}
	form span,
	legend {
		font-size: 0.85rem;
		color: var(--soft);
	}
	input[type='search'] {
		display: block;
		width: min(18rem, 100%);
		min-height: 2.75rem;
		margin-top: 0.3rem;
		padding: 0 0.8rem;
		border: 1px solid var(--edge);
		border-radius: 8px;
		background: var(--panel);
		color: var(--text);
		font: inherit;
	}
	fieldset {
		border: 0;
		display: flex;
		flex-wrap: wrap;
		gap: 0.4rem;
	}
	legend {
		margin-bottom: 0.3rem;
	}
	.choice {
		position: relative;
		cursor: pointer;
	}
	.choice input {
		position: absolute;
		inset: 0;
		margin: 0;
		opacity: 0;
		cursor: pointer;
	}
	.choice span {
		display: flex;
		align-items: center;
		min-height: 2.75rem;
		padding: 0 0.9rem;
		border: 1px solid var(--edge);
		border-radius: 8px;
		font-size: 0.95rem;
	}
	.choice input:checked + span {
		background: var(--fill);
		border-color: var(--fill);
		color: var(--on-fill);
		font-weight: 620;
	}
	.choice input:focus-visible + span {
		outline: 2px solid var(--accent);
		outline-offset: 2px;
	}
	section {
		margin-top: 1.75rem;
	}
	h2 {
		margin-bottom: 0.6rem;
		overflow-wrap: anywhere;
	}
	.episode {
		flex: 1;
		min-width: 0;
		overflow-wrap: anywhere;
	}
	.state {
		display: flex;
		align-items: center;
		gap: 0.5rem;
	}
</style>

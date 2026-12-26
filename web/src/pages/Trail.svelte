<script lang="ts">
	import { untrack } from 'svelte';
	import { get, type Line, type Lines } from '../lib/api';
	import { ago, KINDS, line, outcome } from '../lib/words';

	const { changed }: { changed: number } = $props();
	const EACH = 20;
	let lines = $state<Line[]>([]);
	let more = $state(false);
	let kind = $state('');
	let stage = $state<'reading' | 'there' | 'lost'>('reading');
	let asked = 0;
	let now = $state(0);

	async function read(before?: number) {
		const mine = ++asked;
		const which = `${before ? `&before=${before}` : ''}${kind ? `&what=${kind}` : ''}`;
		try {
			const found = await get<Lines>(`record?limit=${EACH}${which}`);
			if (mine !== asked) return; // another kind was chosen in the meantime
			lines = before ? [...lines, ...found.lines] : found.lines;
			more = found.more;
			now = Date.now() / 1000;
			stage = 'there';
		} catch {
			if (mine === asked) stage = 'lost';
		}
	}

	// Again for another kind, and after something was changed on this page.
	$effect(() => {
		void [changed, kind];
		untrack(() => void read());
	});
</script>

<section aria-labelledby="record">
	<div class="head">
		<h2 id="record">What was done here</h2>
		<div>
			<label for="kind">Show</label>
			<select id="kind" bind:value={kind}>
				<option value="">everything</option>
				{#each KINDS as [what, name] (what)}<option value={what}>{name}</option>{/each}
			</select>
		</div>
	</div>
	{#if stage === 'lost'}
		<p class="soft">This could not be read. Load the page again.</p>
	{:else if stage === 'there'}
		<ul class="rows panel">
			{#each lines as one (one.id)}
				<li>
					<span>
						<strong>{line(one.what)}</strong>
						{#if one.about}<span> · {one.about}</span>{/if}
						{#if outcome(one.result)}<span class="bad"> · {outcome(one.result)}</span>{/if}
						{#if one.who}<br /><span class="soft">Session {one.who}</span>{/if}
					</span>
					<time class="soft" datetime={new Date(one.at * 1000).toISOString()} title={new Date(one.at * 1000).toLocaleString()}>{ago(one.at, now)}</time>
				</li>
			{:else}
				<li class="empty">Nothing of this kind yet.</li>
			{/each}
		</ul>
		{#if more}<button class="quiet" onclick={() => read(lines.at(-1)?.id)}>Show older ones</button>{/if}
	{/if}
</section>

<style>
	section {
		margin-top: 2.5rem;
		max-width: 44rem;
	}
	.head {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		justify-content: space-between;
		gap: 0.5rem 1rem;
	}
	select {
		min-height: 2.75rem;
		margin-left: 0.35rem;
		padding: 0 0.6rem;
		border: 1px solid var(--edge);
		border-radius: 8px;
		background: var(--panel);
		color: var(--text);
		font: inherit;
	}
	ul {
		margin-top: 0.9rem;
	}
	li {
		justify-content: space-between;
	}
	li > span {
		min-width: 0;
		overflow-wrap: anywhere;
	}
	time {
		flex: none;
	}
	.bad {
		color: var(--bad);
	}
	button {
		margin-top: 0.9rem;
	}
</style>

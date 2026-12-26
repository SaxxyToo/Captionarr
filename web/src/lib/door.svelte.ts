// Whether a person is signed in, and the ways in and out. captionarr/web.py decides; this only shows it.

import { onSignedOut, type Door } from './api';
import { live } from './live.svelte';

const DOOR = '/api/v1/access';
const AGAIN = 3000;

export interface No {
	reason: string;
	wait: number;
}

class Way {
	state: 'asking' | 'silent' | Door['state'] = $state('asking');
	madeUp = $state(false);
	#key: string | null = null;
	#timer: ReturnType<typeof setTimeout> | undefined;

	constructor() {
		onSignedOut(() => this.ask());
		// Coming back to the page is a use of the session, and it shows whether that has ended in the meantime.
		addEventListener('visibilitychange', () => {
			if (document.visibilityState === 'visible') this.ask();
		});
	}

	async ask() {
		clearTimeout(this.#timer);
		try {
			const answer = await fetch(DOOR);
			if (!answer.ok) throw new Error();
			this.#show(await answer.json());
		} catch {
			if (this.state === 'in') return; // the page says already that the connection is lost
			this.state = 'silent';
			this.#timer = setTimeout(() => this.ask(), AGAIN);
		}
	}

	#show(door: Door) {
		this.#key = door.key;
		this.madeUp = door.made_up;
		if (door.state === this.state) return;
		this.state = door.state;
		if (door.state === 'in') live.start();
		else live.stop();
	}

	setUp = (code: string, password: string) => this.#send('POST', 'setup', { code, password });
	signIn = (password: string) => this.#send('POST', 'session', { password });
	signOut = () => this.#send('DELETE', 'session');
	signOutEverywhere = () => this.#send('DELETE', 'sessions');

	/** Null if it worked. */
	async #send(method: string, what: string, body?: object): Promise<No | null> {
		const headers: Record<string, string> = { 'Content-Type': 'application/json' };
		if (this.#key) headers['X-Captionarr-Key'] = this.#key;
		try {
			const answer = await fetch(`${DOOR}/${what}`, { method, headers, body: body && JSON.stringify(body) });
			const said = await answer.json();
			if (answer.ok) {
				this.#show(said);
				return null;
			}
			// Somebody was faster, or the session or its key is an old one. Then another page is the right one.
			if (['done', 'setup', 'session', 'key'].includes(said.reason)) await this.ask();
			return said;
		} catch {
			return { reason: 'silent', wait: 0 };
		}
	}
}

export const door = new Way();

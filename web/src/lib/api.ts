// The answers of /api/v1. captionarr/views.py says what each field means, and web/tests compares the names.

export interface Job {
	id: number;
	item: number;
	recording: number;
	action: string;
	state: 'queued' | 'claimed' | 'paused' | 'done' | 'cancelled' | 'superseded' | 'failed';
	attempt: number;
	created: number;
	updated: number;
	reason: string | null;
}

export interface Jobs {
	last_event: number;
	more: boolean;
	jobs: Job[];
}

export interface Item {
	id: number;
	work: string | null;
	season: number | null;
	episode: string | null;
	state: 'working' | 'attention' | 'waiting' | 'idle';
	subtitle: boolean;
	open: number;
}

export interface Library {
	last_event: number;
	more: boolean;
	items: Item[];
}

export interface Place {
	item: number;
	recording: number;
	kind: 'doubt' | 'long_word';
	first: number;
	last: number;
	start: number | null;
	end: number | null;
	before: string;
	heard: string;
	after: string;
	candidates: string[];
}

export interface Review {
	last_event: number;
	more: boolean;
	held: Job[];
	places: Place[];
}

export interface Change {
	id: number;
	at: number;
	kind: string;
	job: Job;
}

export interface Look {
	id: string;
	name: string;
	mode: 'dark' | 'light';
	creator: string;
	project: string;
	licence: string;
}

export interface Door {
	state: 'setup' | 'sign_in' | 'in';
	made_up: boolean;
	key: string | null;
}

let signedOut = () => {};
/** What to do when the server says that the session has ended. */
export const onSignedOut = (then: () => void) => (signedOut = then);
export const sayOut = () => signedOut();

export async function get<T>(path: string): Promise<T> {
	const answer = await fetch(`/api/v1/${path}`);
	if (answer.status === 401) sayOut();
	if (!answer.ok) throw new Error(`${path} answered ${answer.status}`);
	return answer.json();
}

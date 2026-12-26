// A page with a made-up library of its own behind it, for every test.

import { test as base, expect } from '@playwright/test';
import { spawn } from 'node:child_process';
import { once } from 'node:events';
import { createInterface } from 'node:readline';
import { fileURLToPath } from 'node:url';

type Word = 'start' | 'stop' | 'add' | 'finish' | 'restore';
interface Library {
	url: string;
	tell(...words: Word[]): Promise<void>;
}

export const test = base.extend<{ library: Library; quiet: void }>({
	library: async ({}, use) => {
		const program = spawn(process.env.PYTHON ?? 'python3', ['-B', fileURLToPath(new URL('serve.py', import.meta.url))], {
			stdio: ['pipe', 'pipe', 'inherit']
		});
		const lines = createInterface({ input: program.stdout })[Symbol.asyncIterator]();
		const answer = async () => {
			const { value, done } = await lines.next();
			if (done) throw new Error('serve.py ended');
			return value;
		};
		const url = `http://127.0.0.1:${await answer()}`;
		await use({
			url,
			async tell(...words) {
				for (const word of words) {
					program.stdin.write(`${word}\n`);
					await answer();
				}
			}
		});
		program.stdin.end();
		if (program.exitCode === null) await once(program, 'exit');
	},
	baseURL: async ({ library }, use) => use(library.url),
	// Every test also fails if the program breaks, or if a page asks another place for anything.
	quiet: [
		async ({ page, library }, use) => {
			const wrong: string[] = [];
			page.on('pageerror', (error) => wrong.push(String(error)));
			page.on('request', (request) => {
				if (new URL(request.url()).origin !== library.url) wrong.push(request.url());
			});
			page.on('console', (message) => {
				if (/content.security.policy/i.test(message.text())) wrong.push(message.text());
			});
			await use();
			expect(wrong).toEqual([]);
		},
		{ auto: true }
	]
});

export { expect };

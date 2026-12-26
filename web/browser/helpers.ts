// What several browser tests need.

import type { Page } from '@playwright/test';
import { expect } from './library';

export const connected = (page: Page) => expect(page.getByRole('status')).toHaveText('Up to date');
export const open = async (page: Page, path: string) => {
	await page.goto(path);
	await connected(page);
};
/** It fits on a phone, and everything that can be used has a name. */
export async function fits(page: Page) {
	expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(0);
	const nameless = await page.locator('a, button, input:not([aria-hidden]), select, textarea').evaluateAll(
		(all) =>
			all.filter((e) => !(e.getAttribute('aria-label') || e.textContent?.trim() || (e as HTMLInputElement).labels?.length))
				.length
	);
	expect(nameless).toBe(0);
}
/** Every text on the page has enough contrast in every theme. */
export async function readable(page: Page, names: string[]) {
	const found = await page.evaluate((names) => {
		const light = (color: string) => {
			const [r, g, b] = color.match(/[\d.]+/g)!.map((v) => {
				const c = Number(v) / 255;
				return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
			}) as [number, number, number];
			return 0.2126 * r + 0.7152 * g + 0.0722 * b;
		};
		const behind = (e: Element | null): string => {
			const color = e ? getComputedStyle(e).backgroundColor : 'rgb(255, 255, 255)';
			return /, 0\)$/.test(color) ? behind(e!.parentElement) : color;
		};
		const texts = [...document.querySelectorAll('#app *')].filter(
			(e) => e.getClientRects().length && [...e.childNodes].some((n) => n.nodeType === 3 && n.textContent!.trim())
		);
		const low: string[] = [];
		for (const name of names) {
			document.documentElement.dataset.theme = name;
			for (const e of texts) {
				const [a, b] = [light(getComputedStyle(e).color), light(behind(e))];
				const contrast = (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
				if (contrast < 4.5) low.push(`${name}: ${contrast.toFixed(2)} ${e.textContent!.slice(0, 30)}`);
			}
		}
		return { texts: texts.length, low };
	}, names);
	expect(found.texts).toBeGreaterThan(5);
	expect(found.low).toEqual([]);
}

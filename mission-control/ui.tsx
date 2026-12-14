// Pieces the list page and the review page share.

import { createContext } from "preact";
import { useEffect, useState } from "preact/hooks";
import type { BotReview } from "./model.ts";

// A pull request in the review queue.
export type QueueItem = {
	repo: string;
	number: number;
	title: string;
	author: string;
	reviewers: string[];
};

export const prKey = (pr: { repo: string; number: number }) =>
	`${pr.repo}#${pr.number}`;

// The review queue: the list's open pull requests, with its filters, in its
// order. The list sets it, and the review page's Next goes through it.
const queue = { items: [] as QueueItem[] };
// Pull requests reviewed on this page since it loaded. The list's copy of
// the reviewers is older than that.
export const reviewedHere = new Set<string>();
const QUEUE_EVENT = "mc-queue";

export function setQueue(items: QueueItem[]) {
	queue.items = items;
	dispatchEvent(new Event(QUEUE_EVENT));
}

export function markReviewed(key: string) {
	reviewedHere.add(key);
	dispatchEvent(new Event(QUEUE_EVENT));
}

// The queue without the viewer's own pull requests and those the viewer has
// reviewed, on GitHub or on a review page. The reviewed pull request with key
// `keep` stays, to count its place.
export function leftToReview(
	items: QueueItem[],
	viewer: string | undefined,
	keep?: string,
): QueueItem[] {
	const me = viewer?.toLowerCase();
	return items.filter(
		(item) =>
			item.author.toLowerCase() !== me &&
			(prKey(item) === keep ||
				(!reviewedHere.has(prKey(item)) &&
					!item.reviewers.some((login) => login.toLowerCase() === me))),
	);
}

export function useQueue(): QueueItem[] {
	const [, bump] = useState(0);
	useEffect(() => {
		const changed = () => bump((n) => n + 1);
		addEventListener(QUEUE_EVENT, changed);
		return () => removeEventListener(QUEUE_EVENT, changed);
	}, []);
	return queue.items;
}

// Inputs that take keys as text. A checkbox or a button does not, so the
// keys work after a click on one.
const NOT_TEXT = new Set(["checkbox", "radio", "button", "submit", "reset"]);

// Whether an element takes keys as text.
export function takesText(target: Element | null | undefined) {
	if (!(target instanceof HTMLElement)) return false;
	if (target.isContentEditable) return true;
	if (target instanceof HTMLInputElement) return !NOT_TEXT.has(target.type);
	return ["TEXTAREA", "SELECT"].includes(target.tagName);
}

export function isTyping(event: KeyboardEvent) {
	return takesText(event.composedPath()[0] as Element | undefined);
}

// Opens a review page in the background, so a switch to it is instant. The
// router sets it.
export const preload = { current: (_path: string) => {} };

// Whether a page is the one on screen. Pages that stay open in the
// background keep their state but leave the keys and the title alone.
export const Active = createContext(true);

// The list's address, with its filters, the last time it showed.
export const listHref = { current: "/" };

// Moves between the list and review pages without a page load, so pages
// opened before keep their state.
export function navigate(href: string, state: unknown = null) {
	history.pushState(state, "", href);
	dispatchEvent(new Event("mc-navigate"));
}

// Back to the list with its filters: a step back in history when the list
// opened this page.
export function goBack() {
	if ((history.state as { fromList?: boolean } | null)?.fromList)
		history.back();
	else navigate(listHref.current);
}

export function el(tag: string, cls: string, text: string) {
	const node = document.createElement(tag);
	node.className = cls;
	node.textContent = text;
	return node;
}

export const count = (n: number, one: string, many = `${one}s`) =>
	`${n} ${n === 1 ? one : many}`;

// A choice the reviewer made, kept for the next visit.
export function saved(key: string) {
	try {
		return localStorage.getItem(key);
	} catch {
		return null;
	}
}

export function save(key: string, value: string) {
	try {
		localStorage.setItem(key, value);
	} catch {}
}

// Links in HTML from GitHub open in a new tab.
export function openLinksInNewTabs(box: HTMLElement) {
	for (const link of box.querySelectorAll("a[href]")) {
		link.setAttribute("target", "_blank");
		link.setAttribute("rel", "noopener");
	}
}

export function lines(n: number) {
	return n >= 1000 ? `${(n / 1000).toFixed(n >= 10000 ? 0 : 1)}k` : String(n);
}

export function ago(iso: string, now: number) {
	const mins = Math.round((now - Date.parse(iso)) / 60000);
	if (mins < 60) return `${mins}m`;
	const hours = Math.round(mins / 60);
	if (hours < 48) return `${hours}h`;
	return `${Math.round(hours / 24)}d`;
}

export const CI_TEXT = {
	success: "CI green",
	failure: "CI failing",
	pending: "CI running",
	none: "No CI",
};

export const REVIEW_MARK = {
	approved: ["✓", "Approved"],
	changes: ["✗", "Changes requested"],
	commented: ["•", "Commented"],
	none: ["", ""],
};

export function jiraHref(base: string, key: string) {
	return `${base.replace(/\/$/, "")}/${key}`;
}

// The badge colour for the review bot's newest review.
export function botClass(review: BotReview | null) {
	if (!review) return "none";
	if (review.stale) return "stale";
	return review.verdict === "lgtm" ? "lgtm" : "findings";
}

export function botTitle(bot: string, review: BotReview | null) {
	if (!review) return `No ${bot} review`;
	return `${bot} review #${review.n}: ${review.verdict || "no verdict"}${review.stale ? ", new commits since" : ""}`;
}

// The page's scheme: a saved choice, else the system's.
export function isDark() {
	const root = document.documentElement;
	return root.dataset.theme
		? root.dataset.theme === "dark"
		: matchMedia("(prefers-color-scheme: dark)").matches;
}

export function ThemeButton() {
	const toggle = () => {
		const next = isDark() ? "light" : "dark";
		document.documentElement.dataset.theme = next;
		try {
			localStorage.setItem("bp-theme", next);
		} catch {}
	};
	return (
		<button type="button" onClick={toggle} title="Toggle light/dark">
			◐
		</button>
	);
}

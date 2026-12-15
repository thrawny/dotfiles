// The review page for one pull request: an overview strip, the description
// and the diff, with a file list to jump between files.
import {
	CodeView,
	type CodeViewItem,
	type CodeViewOptions,
	type FileDiffMetadata,
	getFiletypeFromFileName,
	getSharedHighlighter,
	processFile,
	type SelectedLineRange,
	type ThemedToken,
} from "@pierre/diffs";
import {
	FileTree,
	type FileTreeSortComparator,
	type GitStatus,
} from "@pierre/trees";
import type { ComponentChildren } from "preact";
import { createPortal } from "preact/compat";
import { useContext, useEffect, useMemo, useRef, useState } from "preact/hooks";
import { apiText, lineKey, moduleDiff, moduleStatus } from "./api/compare.ts";
import type {
	ApiModule,
	ApiSites,
	ApiView,
	CallSite,
	SymbolSites,
} from "./api/languages.ts";
import {
	Conversation,
	type Draft,
	liveActions,
	lostDrafts,
	placeThreads,
	rowKey,
	type Talk,
	type TalkActions,
	type TalkNote,
	talkLook,
	talkRow,
	threadRow,
	useTalk,
} from "./discussion.tsx";
import {
	type DiffSide,
	fileTotals,
	isMarkdown,
	lineAnchor,
	newFileText,
	type PR,
	type PRFile,
	patchRows,
	type ReviewEvent,
	rowOf,
	type Thread,
} from "./model.ts";
import {
	Active,
	ago,
	botClass,
	botTitle,
	CI_TEXT,
	count,
	el,
	goBack,
	isDark,
	isTyping,
	jiraHref,
	leftToReview,
	lines,
	markReviewed,
	navigate,
	openLinksInNewTabs,
	preload,
	prKey,
	type QueueItem,
	REVIEW_MARK,
	reviewedHere,
	save,
	saved,
	ThemeButton,
	useQueue,
} from "./ui.tsx";

type Detail = {
	pr: PR;
	bodyHTML: string;
	headSha: string;
	files: PRFile[];
	jiraBase: string;
	// The review bot's name, or "" when none is configured.
	reviewBot: string;
	viewer: string;
	csrfToken: string;
};

// GitHub sends each file's hunks without the git header, so the header is
// rebuilt here for the parser to learn the names and the kind of change.
function toFileDiff(file: PRFile): FileDiffMetadata {
	const before = file.prevPath ?? file.path;
	const header = [`diff --git a/${before} b/${file.path}`];
	if (file.status === "added") header.push("new file mode 100644");
	if (file.status === "removed") header.push("deleted file mode 100644");
	header.push(
		`--- ${file.status === "added" ? "/dev/null" : `a/${before}`}`,
		`+++ ${file.status === "removed" ? "/dev/null" : `b/${file.path}`}`,
	);
	const parsed = processFile(`${header.join("\n")}\n${file.patch ?? ""}\n`, {
		isGitDiff: true,
	});
	if (!parsed) throw new Error(`Cannot read the diff of ${file.path}`);
	parsed.name = file.path;
	if (file.prevPath) {
		parsed.prevName = file.prevPath;
		parsed.type = file.patch ? "rename-changed" : "rename-pure";
	}
	return parsed;
}

// One item of the review: a changed file with its line diff, or a module
// with the diff of what it exports.
type Entry = {
	// The path in the file tree, and the item's id in the viewer.
	id: string;
	// GitHub's status of the file. A module has added, removed, modified, or
	// unchanged when its API is the same at both commits.
	status: string;
	generated: boolean;
	file?: PRFile;
	module?: ApiModule;
};

// Where to scroll once the diff shows: an item, or a line in it.
// plain leaves the line unmarked.
type Focus = {
	id: string;
	line?: number;
	side?: "deletions" | "additions";
	plain?: boolean;
};

// The review's items. With an API view, each module stands in for the
// changed files it covers, and the other files keep their line diffs.
function reviewEntries(files: PRFile[], view: ApiView | null): Entry[] {
	const byPath = new Map(files.map((f) => [f.path, f]));
	const covered = new Set(view?.modules.flatMap((m) => m.files));
	return [
		...(view?.modules ?? []).map((module) => ({
			id: module.id,
			status: moduleStatus(module),
			generated: module.files.every((path) => byPath.get(path)?.generated),
			module,
		})),
		...files
			.filter((f) => !covered.has(f.path))
			.map((f) => ({
				id: f.path,
				status: f.status,
				generated: f.generated,
				file: f,
			})),
	];
}

// The text of an entry that reads as a file, without diff markup: a new
// file, a new module, or a module whose API did not change.
function plainText(entry: Entry): string | null {
	if (entry.file) return newFileText(entry.file);
	const head = entry.module?.head;
	return head && entry.status !== "modified" ? apiText(head) : null;
}

// whole keeps every line of a module's API in the diff, so a declaration
// that did not change is there to show its call sites.
function entryDiff(entry: Entry, whole = false): FileDiffMetadata {
	if (entry.file) return toFileDiff(entry.file);
	const module = entry.module as ApiModule;
	return moduleDiff(
		module,
		whole ? (module.head?.lines.length ?? 0) : undefined,
	);
}

// The declarations of a module that are used somewhere, by the line of the
// head API text that declares them.
function declaredLines(
	module: ApiModule,
	sites: ApiSites | null,
): Map<number, SymbolSites> {
	const found = new Map<number, SymbolSites>();
	const head = module.head;
	if (!sites || !head) return found;
	const lineOf = new Map<string, number>();
	head.targets.forEach(([file, line], i) => {
		const key = `${head.sources[file]}:${line}`;
		if (file >= 0 && !lineOf.has(key)) lineOf.set(key, i + 1);
	});
	for (const symbol of sites.symbols) {
		if (symbol.module !== module.id) continue;
		const line = lineOf.get(`${symbol.file}:${symbol.line}`);
		// A declaration the view hides has no line.
		if (line !== undefined && !found.has(line)) found.set(line, symbol);
	}
	return found;
}

// A declaration's first run of changed lines.
type Change = { first: number; last: number };

// Of a module's declarations, the ones the pull request changed, with their
// first run of changed lines: a declaration runs to the next one, or to a
// blank line.
function changedLines(
	module: ApiModule,
	declared: number[],
): Map<number, Change> {
	const head = module.head?.lines ?? [];
	const found = new Map<number, Change>();
	if (!module.base) {
		for (const line of declared) found.set(line, { first: line, last: line });
		return found;
	}
	const key = lineKey(module.language);
	const before = new Set(module.base.lines.map(key));
	const starts = new Set(declared);
	for (const line of declared)
		for (let at = line; at <= head.length; at++) {
			const text = head[at - 1];
			if (!text.trim() || (at > line && starts.has(at))) break;
			if (!before.has(key(text))) {
				let end = at;
				while (
					end < head.length &&
					head[end].trim() &&
					!starts.has(end + 1) &&
					!before.has(key(head[end]))
				)
					end++;
				found.set(line, { first: at, last: end });
				break;
			}
		}
	return found;
}

// Shiki's JavaScript regex engine can take seconds or hang on some Go code,
// where Oniguruma, its WebAssembly engine, takes milliseconds.
const HIGHLIGHTER = "shiki-wasm";

// The lines a diff shows around a change.
const DIFF_CONTEXT = 3;

// What a call-site row under a declaration shows.
// away: the row sits under a change, not under the declaration's first line.
type SiteNote = {
	id: string;
	symbol: SymbolSites;
	open: boolean;
	away?: boolean;
};

const siteKey = (id: string, symbol: SymbolSites) => `${id}\n${symbol.name}`;

// One list for "no threads", so the items are not made again on every draw
// while the discussion is off.
const NO_THREADS: Thread[] = [];

// What a row under a line holds: the call sites of a declaration, or the
// review comments on the line.
type Note = SiteNote | TalkNote;

// The viewer's name for a side of a diff.
const viewerSide = (side: DiffSide) =>
	side === "LEFT" ? ("deletions" as const) : ("additions" as const);

// A row of the diff to scroll to: one with an open thread, for the keys
// that go through them, or one with a new comment box. `near` scrolls only
// as far as it takes to show a line.
type Stop = { id: string; side: DiffSide; line: number; near?: boolean };

// Call sites in a row of one file, as one piece of its text.
type Snippet = Omit<CallSite, "line"> & { hits: number[] };

function snippets(sites: CallSite[]): Snippet[] {
	const out: Snippet[] = [];
	for (const site of sites) {
		const above = out[out.length - 1];
		if (
			above &&
			above.file === site.file &&
			!above.possible === !site.possible &&
			site.first <= above.last + 1 &&
			site.first >= above.first
		) {
			above.last = Math.max(above.last, site.last);
			above.hits.push(site.line);
			continue;
		}
		const { line, ...rest } = site;
		out.push({ ...rest, hits: [line] });
	}
	return out;
}

// What a file's patch changed, by line of the head commit: the lines it
// added, and the lines it removed just above a line.
type Marks = { added: Set<number>; removed: Map<number, string[]> };

function patchMarks(patch: string): Marks {
	const added = new Set<number>();
	const removed = new Map<number, string[]>();
	let line = 0;
	let gone: string[] = [];
	const settle = () => {
		if (gone.length === 0) return;
		removed.set(line, [...(removed.get(line) ?? []), ...gone]);
		gone = [];
	};
	for (const text of patch.split("\n")) {
		const hunk = text.match(/^@@ -\d+(?:,\d+)? \+(\d+)/);
		if (hunk) {
			settle();
			line = Number(hunk[1]);
		} else if (text.startsWith("-")) gone.push(text.slice(1));
		else if (text.startsWith("+")) {
			settle();
			added.add(line++);
		} else if (text.startsWith(" ") || text === "") {
			settle();
			line++;
		}
	}
	settle();
	return { added, removed };
}

// Whether the pull request changed a line in a range of head lines.
function editedIn(marks: Marks | undefined, first: number, last: number) {
	if (!marks) return false;
	for (let line = first; line <= last; line++)
		if (marks.added.has(line) || (line > first && marks.removed.has(line)))
			return true;
	return false;
}

// The lines a call site shows above itself before the rest is asked for.
const SITE_LINES_ABOVE = 4;

type SiteActions = {
	toggle: (note: SiteNote) => void;
	// Opens a line of a file at the head commit.
	open: (note: SiteNote, file: string, line: number) => void;
	url: (file: string, line: number) => string;
	// The snippets shown in full, by key.
	wide: Set<string>;
	// Per file, the text of the lines its call sites show.
	lines: ApiSites["lines"];
	// Per file the pull request changed, what its patch changed.
	marks: Map<string, Marks>;
};

// Call site code takes the viewer's themes. Each token carries both
// colours, as --site-light and --site-dark, and style.css picks one.
const SITE_THEMES = { light: "github-light", dark: "monokai" } as const;
// The tokens of a call site's lines, by its key, so a redraw paints at once.
const siteTokens = new Map<string, ThemedToken[][]>();

async function siteHighlight(
	key: string,
	file: string,
	first: number,
	last: number,
	text: Record<number, string>,
): Promise<ThemedToken[][] | null> {
	const known = siteTokens.get(key);
	if (known) return known;
	const lang = getFiletypeFromFileName(file);
	if (!lang || lang === "text") return null;
	const highlighter = await getSharedHighlighter({
		themes: [SITE_THEMES.light, SITE_THEMES.dark],
		langs: [lang],
		preferredHighlighter: HIGHLIGHTER,
	});
	const code: string[] = [];
	for (let number = first; number <= last; number++)
		code.push(text[number] ?? "");
	const { tokens } = highlighter.codeToTokens(code.join("\n"), {
		lang,
		themes: SITE_THEMES,
		defaultColor: false,
		cssVariablePrefix: "--site-",
	});
	siteTokens.set(key, tokens);
	return tokens;
}

// Puts a line's tokens in place of its plain text.
function paintLine(span: HTMLElement, tokens: ThemedToken[] | undefined) {
	if (!tokens) return;
	span.replaceChildren(
		...tokens.map((token) => {
			const part = document.createElement("span");
			part.textContent = token.content;
			for (const [name, value] of Object.entries(token.htmlStyle ?? {}))
				part.style.setProperty(name, value);
			return part;
		}),
	);
}

// The row under a declaration that counts its call sites, and, once open,
// the code of each.
function siteRow(note: SiteNote, actions: SiteActions): HTMLElement {
	const { symbol } = note;
	const box = el("div", note.open ? "sites open" : "sites", "");
	const row = el("button", "sites-row", "") as HTMLButtonElement;
	row.type = "button";
	row.title = `Where ${symbol.name} is used (r)`;
	row.onclick = () => actions.toggle(note);
	const shown = symbol.sites;
	const edited = (site: { file: string; first: number; last: number }) =>
		editedIn(actions.marks.get(site.file), site.first, site.last);
	const parts = [
		[shown.filter(edited).length, "edited"],
		[
			shown.filter((s) => s.changed && !edited(s)).length,
			"in this pull request",
		],
		[shown.filter((s) => s.test).length, "in tests"],
		[shown.filter((s) => s.possible).length, "by name only"],
	] as const;
	row.append(
		el("span", "sites-fold", note.open ? "▾" : "▸"),
		el(
			"span",
			"",
			`${note.away ? `${symbol.name}: ` : ""}${count(symbol.total, "call site")}`,
		),
		el(
			"span",
			"muted",
			parts
				.filter(([n]) => n > 0)
				.map(([n, text]) => `${n} ${text}`)
				.join(" · "),
		),
	);
	box.append(row);
	if (!note.open) return box;

	// The call sites the pull request edited come first.
	const all = snippets(shown);
	for (const snippet of [
		...all.filter(edited),
		...all.filter((s) => !edited(s)),
	]) {
		const marks = actions.marks.get(snippet.file);
		const key = `${siteKey(note.id, symbol)}\n${snippet.file}:${snippet.hits[0]}`;
		const section = el("section", "site", "");
		const draw = () => {
			section.replaceChildren();
			const head = el("div", "site-head", "");
			const at = el(
				"a",
				"site-at",
				`${snippet.file}:${snippet.hits[0]}`,
			) as HTMLAnchorElement;
			at.href = actions.url(snippet.file, snippet.hits[0]);
			at.title = snippet.changed
				? "Open in the line diff"
				: "Open on GitHub: the pull request left this file alone";
			at.onclick = (event) => {
				if (event.metaKey || event.ctrlKey) return;
				event.preventDefault();
				actions.open(note, snippet.file, snippet.hits[0]);
			};
			head.append(at);
			if (snippet.within)
				head.append(el("span", "muted", `in ${snippet.within}`));
			if (edited(snippet)) {
				const tag = el("span", "gen edited", "edited");
				tag.title = "The pull request changed these lines";
				head.append(tag);
			} else if (snippet.changed) head.append(el("span", "gen", "in this PR"));
			if (snippet.test) head.append(el("span", "gen", "test"));
			if (snippet.possible) {
				const tag = el("span", "gen", "by name");
				tag.title =
					"A method of this name is called here. The type it is called on is not known.";
				head.append(tag);
			}
			// The lines above the first call start hidden.
			const from = Math.max(snippet.first, snippet.hits[0] - SITE_LINES_ABOVE);
			// A line or two more is not worth a click.
			const above = from - snippet.first;
			const hidden = actions.wide.has(key) || above <= 2 ? 0 : above;
			if (hidden > 0) {
				const more = el(
					"button",
					"site-more",
					`↑ ${count(hidden, "line")}`,
				) as HTMLButtonElement;
				more.type = "button";
				more.title = snippet.within
					? `Show the lines from the start of ${snippet.within}`
					: "Show the lines above";
				more.onclick = () => {
					actions.wide.add(key);
					draw();
				};
				head.append(more);
			}
			const code = el("div", "site-code", "");
			const text = actions.lines[snippet.file] ?? {};
			const spans: [number, HTMLElement][] = [];
			for (
				let number = snippet.first + hidden;
				number <= snippet.last;
				number++
			) {
				// The lines the pull request removed show above the line after.
				for (const text of marks?.removed.get(number) ?? []) {
					if (number === snippet.first + hidden) break;
					const gone = el("div", "site-line del", "");
					gone.append(
						el("span", "site-no", "−"),
						el("span", "site-text", text),
					);
					code.append(gone);
				}
				const line = el(
					"div",
					[
						"site-line",
						snippet.hits.includes(number) && "hit",
						marks?.added.has(number) && "add",
					]
						.filter(Boolean)
						.join(" "),
					"",
				);
				const span = el("span", "site-text", text[number] ?? "");
				spans.push([number, span]);
				line.append(el("span", "site-no", String(number)), span);
				code.append(line);
			}
			section.append(head, code);
			// The whole snippet is highlighted at once, so a string or comment
			// over several lines keeps its colour.
			const paint = (tokens: ThemedToken[][] | null) => {
				if (tokens)
					for (const [number, span] of spans)
						paintLine(span, tokens[number - snippet.first]);
			};
			const ready = siteTokens.get(key);
			if (ready) paint(ready);
			else
				siteHighlight(key, snippet.file, snippet.first, snippet.last, text)
					.then(paint)
					.catch(() => {});
		};
		draw();
		box.append(section);
	}
	if (symbol.total > shown.length)
		box.append(
			el(
				"p",
				"muted site-rest",
				`The first ${shown.length} of ${symbol.total} are shown.`,
			),
		);
	return box;
}

// An entry with nothing to expand: a deleted file or module, or a file
// GitHub sent no patch for.
function staysShut(entry: Entry) {
	return entry.status === "removed" || (!!entry.file && !entry.file.patch);
}

// Whether a file's line diff shows a line. GitHub's patch holds the changed
// lines and three lines around them.
function showsLine(file: PRFile, side: "base" | "head", line: number) {
	if (file.status === "removed" || !file.patch) return false;
	if (newFileText(file) !== null) return side === "head";
	return toFileDiff(file).hunks.some((hunk) =>
		side === "head"
			? line >= hunk.additionStart &&
				line < hunk.additionStart + hunk.additionCount
			: line >= hunk.deletionStart &&
				line < hunk.deletionStart + hunk.deletionCount,
	);
}

type Mode = "diff" | "api";

type SitesState = {
	data: ApiSites | null;
	loading: boolean;
	error: string | null;
};

type ApiState = {
	// The newest view that arrived, and the settings it was made with.
	view: ApiView | null;
	settings: string;
	loading: boolean;
	error: string | null;
};

export function Review({ repo, number }: { repo: string; number: number }) {
	const [data, setData] = useState<Detail | null>(null);
	const [error, setError] = useState<string | null>(null);
	const [now, setNow] = useState(Date.now());
	// The reviewer's choices hold for every pull request.
	const [mode, setMode] = useState<Mode>(() =>
		saved("mc-view") === "api" ? "api" : "diff",
	);
	// Call sites show unless the reviewer hid them. The choice holds for
	// every pull request.
	const [showSites, setShowSites] = useState(
		() => saved("mc-api-sites") !== "0",
	);
	const [comments, setComments] = useState(
		() => saved("mc-api-comments") === "1",
	);
	// Whether the API view shows unexported declarations.
	const [unexported, setUnexported] = useState(
		() => saved("mc-api-private") === "1",
	);
	// One file at a time, for a long pull request. Off when a page opens.
	const [oneFile, setOneFile] = useState(false);
	const [api, setApi] = useState<ApiState>({
		view: null,
		settings: "",
		loading: true,
		error: null,
	});
	const [focus, setFocus] = useState<Focus | null>(null);
	// The call sites of the modules' declarations, once they arrived.
	const [sites, setSites] = useState<SitesState>({
		data: null,
		loading: false,
		error: null,
	});
	// The declarations whose call sites are open, and the modules that show
	// the call sites of every declaration. Kept here, so a visit to the line
	// diff does not close them.
	const [openSites, setOpenSites] = useState<Set<string>>(() => new Set());
	const [allSites, setAllSites] = useState<Set<string>>(() => new Set());
	const wideSites = useRef(new Set<string>());
	// The declaration a call site was opened from, to come back to.
	const cameFrom = useRef<Focus | null>(null);
	const active = useContext(Active);
	// The item at the top of the diff, or null above the first one.
	const currentId = useRef<string | null>(null);

	// A reload after a review keeps the diff when the head is the same.
	const load = () =>
		fetch(`/api/pr/${repo}/${number}`)
			.then(async (res) => {
				const json = (await res.json()) as Detail & { error?: string };
				if (!res.ok) throw new Error(json.error ?? `HTTP ${res.status}`);
				setData((old) =>
					old && old.headSha === json.headSha
						? { ...json, files: old.files }
						: json,
				);
				setNow(Date.now());
			})
			.catch((e: Error) => setError(e.message));

	useEffect(() => {
		load();
	}, [repo, number]);
	// A page shown again from the background catches up with GitHub. The
	// diff stays when the head did not move.
	const shownBefore = useRef(active);
	useEffect(() => {
		if (active && !shownBefore.current) load();
		shownBefore.current = active;
	}, [active]);

	// The API view loads beside the pull request, so the switch finds it
	// ready. It loads again when a setting changes, and when the pull request
	// got new commits.
	const settings = [comments && "comments", unexported && "private"]
		.filter(Boolean)
		.join("&");
	const apiKey = `${repo}#${number}:${settings}`;
	const loadedKey = useRef("");
	const behind = !!data && !!api.view && api.view.headSha !== data.headSha;
	useEffect(() => {
		if (loadedKey.current === apiKey && !behind) return;
		loadedKey.current = apiKey;
		let stale = false;
		setApi((old) => ({ ...old, loading: true, error: null }));
		fetch(`/api/pr/${repo}/${number}/api?${settings}`)
			.then(async (res) => {
				const json = (await res.json()) as ApiView & { error?: string };
				if (!res.ok) throw new Error(json.error ?? `HTTP ${res.status}`);
				if (stale) return;
				// The new view replaces the items, so the place is kept.
				setFocus(currentId.current ? { id: currentId.current } : null);
				setApi({ view: json, settings, loading: false, error: null });
			})
			.catch((e: Error) => {
				if (!stale)
					setApi((old) => ({ ...old, loading: false, error: e.message }));
			});
		return () => {
			stale = true;
		};
	}, [apiKey, behind]);

	useEffect(() => {
		if (!active) return;
		document.title = data
			? `${data.pr.title} · ${repo}#${number}`
			: `${repo}#${number}`;
	}, [data, active]);

	// The review comments and the conversation, while their switch is on.
	const talk = useTalk(repo, number, data, active, load);
	// A thread's lines are those of the discussion's head commit, so threads
	// are placed only in the diff of that commit.
	const threads =
		talk.data && talk.data.headSha === data?.headSha
			? talk.data.threads
			: NO_THREADS;
	const placed = useMemo(
		() => placeThreads(data?.files ?? [], threads),
		[data?.files, threads],
	);
	const openThreads = threads.filter((thread) => !thread.resolved).length;
	// The comment boxes the diff has no row for any more.
	const strayDrafts = talk.on
		? lostDrafts(data?.files ?? [], talk.ui.drafts.values())
		: [];

	const key = `${repo}#${number}`;
	const view = api.view;
	const modules = view?.modules ?? [];
	// Without a module there is nothing the API view could show.
	const shown: Mode | "wait" =
		mode === "diff" || (!api.loading && modules.length === 0)
			? "diff"
			: modules.length > 0
				? "api"
				: "wait";
	const entries = useMemo(
		() => reviewEntries(data?.files ?? [], shown === "api" ? view : null),
		[data?.files, view, shown],
	);

	// The call sites load once the API view shows: the first search of a
	// repository fetches every source file.
	const sitesKey =
		data && shown === "api" && showSites ? `${key}@${data.headSha}` : "";
	const sitesLoaded = useRef("");
	useEffect(() => {
		if (!sitesKey || sitesLoaded.current === sitesKey) return;
		sitesLoaded.current = sitesKey;
		setSites({ data: null, loading: true, error: null });
		fetch(`/api/pr/${repo}/${number}/sites`)
			.then(async (res) => {
				const json = (await res.json()) as ApiSites & { error?: string };
				if (!res.ok) throw new Error(json.error ?? `HTTP ${res.status}`);
				if (sitesLoaded.current === sitesKey)
					setSites({ data: json, loading: false, error: null });
			})
			.catch((e: Error) => {
				if (sitesLoaded.current === sitesKey)
					setSites({ data: null, loading: false, error: e.message });
			});
	}, [sitesKey]);
	// Call sites of another commit than the view's would sit on wrong lines.
	const shownSites =
		sites.data && sites.data.headSha === view?.headSha ? sites.data : null;

	// The other view opens at the item that was being read, or at the
	// declaration a call site was opened from.
	const show = (next: Mode) => {
		const id = currentId.current;
		const module =
			next === "api"
				? modules.find((m) => id && m.files.includes(id))
				: modules.find((m) => m.id === id);
		const target = next === "api" ? module?.id : module?.files[0];
		const back = next === "api" ? cameFrom.current : null;
		cameFrom.current = null;
		setFocus(back ?? (id ? { id: target ?? id } : null));
		setMode(next);
		save("mc-view", next);
	};
	const toggleSites = () => {
		save("mc-api-sites", showSites ? "0" : "1");
		setShowSites(!showSites);
	};
	const toggleComments = () => {
		save("mc-api-comments", comments ? "0" : "1");
		setComments(!comments);
	};
	const toggleUnexported = () => {
		save("mc-api-private", unexported ? "0" : "1");
		setUnexported(!unexported);
	};

	// A line of a file on GitHub, at one of the view's commits.
	const lineUrl = (at: "base" | "head", path: string, line: number) => {
		const sha = at === "head" ? view?.headSha : view?.baseSha;
		const repoUrl = data?.pr.url.replace(/\/pull\/\d+$/, "");
		return `${repoUrl}/blob/${sha}/${path.split("/").map(encodeURIComponent).join("/")}#L${line}`;
	};

	// Opens a line of a file: in the line diff when the diff shows that
	// line, else on GitHub.
	const openLine = (at: "base" | "head", path: string, line: number) => {
		if (!data || !view) return false;
		const file = data.files.find(
			(f) => (at === "head" ? f.path : (f.prevPath ?? f.path)) === path,
		);
		if (file && showsLine(file, at, line)) {
			setFocus({
				id: file.path,
				line,
				side: at === "head" ? "additions" : "deletions",
			});
			// The saved choice stays: this is a visit to the line diff.
			setMode("diff");
			return true;
		}
		window.open(lineUrl(at, path, line), "_blank", "noopener");
		return false;
	};

	// From a line of API text to its source.
	const openSource = (module: ApiModule, at: "base" | "head", line: number) => {
		const side = module[at];
		const target = side?.targets[line - 1];
		if (!side || !target || target[0] < 0) return;
		openLine(at, side.sources[target[0]], target[1]);
	};

	// From a call site to its line. The API view opens again at the
	// declaration it was opened from.
	const openSite = (from: Focus, path: string, line: number) => {
		if (openLine("head", path, line)) cameFrom.current = from;
	};

	const queued = leftToReview(useQueue(), data?.viewer, key);
	const at = queued.findIndex((item) => prKey(item) === key);
	// The queue wraps: after the last pull request comes the first one left.
	const others = queued.length - (at >= 0 ? 1 : 0);
	const next =
		others > 0 ? queued[at >= 0 ? (at + 1) % queued.length : 0] : undefined;
	const previous =
		others > 0
			? queued[((at >= 0 ? at : 0) - 1 + queued.length) % queued.length]
			: undefined;
	const goTo = (item: QueueItem | undefined) => {
		if (item) navigate(`/pr/${item.repo}/${item.number}`);
	};
	// The next pull request loads behind this one, so Next is instant.
	const nextPath = next && `/pr/${next.repo}/${next.number}`;
	useEffect(() => {
		if (active && nextPath && data) preload.current(nextPath);
	}, [active, nextPath, !!data]);

	// The keys are codediff.nvim's: a and s switch the view, C shows comments
	// and P shows unexported declarations. n and p go through the queue, and
	// d switches the discussion.
	useEffect(() => {
		if (!active) return;
		const onKey = (event: KeyboardEvent) => {
			if (event.metaKey || event.ctrlKey || event.altKey || isTyping(event))
				return;
			if (event.key === "n" && next) goTo(next);
			else if (event.key === "p" && previous) goTo(previous);
			else if ((event.key === "a" || event.key === "s") && modules.length > 0)
				show(mode === "api" ? "diff" : "api");
			else if (event.key === "d") talk.toggle();
			else if (event.key === "C" && shown === "api") toggleComments();
			else if (event.key === "P" && shown === "api") toggleUnexported();
			else return;
			event.preventDefault();
			event.stopPropagation();
		};
		// The capture phase sees a key before a focused button, checkbox or
		// the file tree does, so the review keys work wherever focus is.
		window.addEventListener("keydown", onKey, true);
		return () => window.removeEventListener("keydown", onKey, true);
	});

	const changed = modules.filter((m) => moduleStatus(m) !== "unchanged").length;
	const queueTools = queued.length > 0 && (
		<span class="queue">
			<span class="muted">
				{at >= 0
					? `${at + 1} of ${queued.length}`
					: `${queued.length} to review`}
			</span>
			<button
				type="button"
				class={reviewedHere.has(key) ? "next ready" : "next"}
				disabled={!next}
				onClick={() => goTo(next)}
				title={
					next
						? `Next: ${next.repo}#${next.number} ${next.title} (n). The one before: p`
						: "Nothing left to review in the list"
				}
			>
				Next →
			</button>
		</span>
	);
	const switcher = (
		<span class="view-switch">
			<button
				type="button"
				class={oneFile ? "one-file on" : "one-file"}
				aria-pressed={oneFile}
				onClick={() => setOneFile(!oneFile)}
				title="Show one file at a time (f). Space or Tab goes to the next file, Shift goes back."
			>
				One file
			</button>
			<button
				type="button"
				class={talk.on ? "talk-toggle on" : "talk-toggle"}
				aria-pressed={talk.on}
				onClick={talk.toggle}
				title={
					talk.error
						? `Could not load the discussion: ${talk.error}`
						: "Show review comments in the line diff, with a + beside a line to write one, and the conversation under the description (d)"
				}
			>
				Discussion
				{talk.on && talk.loading ? (
					<i class="spinner" />
				) : talk.on && talk.error ? (
					<span class="refused">!</span>
				) : (
					talk.on &&
					openThreads > 0 && (
						<span
							class="count"
							title={`${count(openThreads, "thread")} not resolved`}
						>
							{openThreads}
						</span>
					)
				)}
			</button>
			{api.error && (
				<span class="refused" title={api.error}>
					No API view
				</span>
			)}
			{view?.errors.map((message) => (
				<span class="refused" title={message}>
					{message.split(":")[0]} API failed
				</span>
			))}
			{shown === "api" && showSites && sites.loading && (
				<span
					class="muted finding"
					title="Reading where the rest of the repository uses the changed modules"
				>
					Call sites <i class="spinner" />
				</span>
			)}
			{shown === "api" && showSites && sites.error && (
				<span class="refused" title={sites.error}>
					No call sites
				</span>
			)}
			{shown === "api" &&
				showSites &&
				shownSites?.errors.map((message) => (
					<span class="refused" title={message}>
						No {message.split(":")[0]} call sites
					</span>
				))}
			{shown === "api" && (
				<label title="Show where the rest of the repository uses the changed modules">
					<input type="checkbox" checked={showSites} onChange={toggleSites} />
					Call sites
				</label>
			)}
			{shown === "api" && (
				<label title="Show comments in the API view (C)">
					<input type="checkbox" checked={comments} onChange={toggleComments} />
					Comments
				</label>
			)}
			{shown === "api" && (
				<label title="Show unexported declarations in the API view (P)">
					<input
						type="checkbox"
						checked={unexported}
						onChange={toggleUnexported}
					/>
					Unexported
				</label>
			)}
			<span class="segments">
				<button
					type="button"
					class={shown === "diff" ? "on" : ""}
					aria-pressed={shown === "diff"}
					onClick={() => show("diff")}
					title="The line diff (a)"
				>
					Diff
				</button>
				<button
					type="button"
					class={shown === "diff" ? "" : "on"}
					aria-pressed={shown !== "diff"}
					disabled={!api.loading && modules.length === 0}
					onClick={() => show("api")}
					title={
						api.loading || modules.length > 0
							? "What each changed module exports, without bodies (a)"
							: "No changed module has an API view"
					}
				>
					API
					{api.loading ? (
						<i class="spinner" />
					) : (
						modules.length > 0 && <span class="count">{changed}</span>
					)}
				</button>
			</span>
		</span>
	);

	return (
		<div class="review-page">
			{error && <p class="error">Could not load the pull request: {error}</p>}
			{!data && !error && (
				<p class="muted">
					Loading {repo}#{number}…
				</p>
			)}
			{data && (
				<>
					<Strip
						data={data}
						now={now}
						reload={load}
						tools={switcher}
						queue={queueTools}
					/>
					{shown === "wait" ? (
						<p class="muted">Reading the API of the changed modules…</p>
					) : (
						<Diff
							// A view of its own for each set of items.
							key={shown === "api" ? `api:${api.settings}` : "diff"}
							entries={entries}
							prFiles={data.files}
							prUrl={data.pr.url}
							markdownUrl={`/api/pr/${repo}/${number}/markdown?head=${data.headSha}`}
							header={
								<>
									<Description html={data.bodyHTML} />
									{talk.on && (
										<Conversation
											talk={talk}
											loose={placed.loose}
											drafts={strayDrafts}
										/>
									)}
								</>
							}
							// Threads sit on lines of files, which the line diff shows.
							talk={talk.on && shown === "diff" ? talk : null}
							threads={placed.byPath}
							conversation={
								talk.on
									? (talk.data?.timeline.length ?? 0) +
										placed.loose.length +
										strayDrafts.length
									: null
							}
							focus={focus}
							onCurrent={(id) => {
								currentId.current = id;
							}}
							oneFile={oneFile}
							setOneFile={setOneFile}
							openSource={openSource}
							sites={shown === "api" && showSites ? shownSites : null}
							openSite={openSite}
							siteUrl={(path, line) => lineUrl("head", path, line)}
							openSites={openSites}
							setOpenSites={setOpenSites}
							allSites={allSites}
							setAllSites={setAllSites}
							wideSites={wideSites.current}
						/>
					)}
				</>
			)}
		</div>
	);
}

const LIST_KEYS: [string, string][] = [
	["n", "The next pull request to review"],
	["r", "Refresh the list"],
	["?", "This list"],
];

const KEYS: [string, string][] = [
	["Space, Tab", "Next file, one at a time. Shift: the file before"],
	["j, k", "Next or previous file"],
	["Home, End", "The description, or the bottom of the page"],
	["f", "One file at a time, or all files"],
	["x", "Fold or unfold the current file"],
	["w", "Full width or reading width"],
	["v", "A changed Markdown file: diff, or rendered as it is now"],
	["a, s", "Diff or API view"],
	["C, P", "Comments or unexported declarations, in the API view"],
	["r", "Open or close the call sites of the current module"],
	["R", "Call sites of every declaration, or of the changed ones"],
	["d", "Discussion: review comments in the diff, and the conversation"],
	["c", "Comment on the marked lines, or on the current file"],
	["t, T", "Next or previous open thread"],
	["n, p", "Next or previous pull request to review"],
	["A, A", "Approve: the first press arms, the second posts"],
	["Enter", "Post the armed approval"],
	["Escape", "Cancel the approval, close the comment box, or unmark lines"],
	["g", "Back to the list"],
	["?", "This list"],
];

// The keys, shown by ? on any page: on the list, its own keys come first.
// Escape or a click outside closes it.
export function KeyHelp({ onList }: { onList: boolean }) {
	const dialog = useRef<HTMLDialogElement>(null);
	useEffect(() => {
		const onKey = (event: KeyboardEvent) => {
			if (
				event.key !== "?" ||
				event.metaKey ||
				event.ctrlKey ||
				isTyping(event)
			)
				return;
			const box = dialog.current;
			if (!box) return;
			if (box.open) box.close();
			else box.showModal();
			event.preventDefault();
			event.stopPropagation();
		};
		window.addEventListener("keydown", onKey, true);
		return () => window.removeEventListener("keydown", onKey, true);
	}, []);
	return (
		// closedby="any" closes it on a click outside, as on Escape.
		<dialog class="key-help" ref={dialog} {...{ closedby: "any" }}>
			{onList && (
				<>
					<h2>Keys on the list</h2>
					<KeyList keys={LIST_KEYS} />
				</>
			)}
			<h2>{onList ? "Keys on a review page" : "Keys"}</h2>
			<KeyList keys={KEYS} />
		</dialog>
	);
}

function KeyList({ keys }: { keys: [string, string][] }) {
	return (
		<dl>
			{keys.map(([names, text]) => (
				<>
					<dt>
						{names.split(", ").map((name) => (
							<kbd>{name}</kbd>
						))}
					</dt>
					<dd>{text}</dd>
				</>
			))}
		</dl>
	);
}

function Strip({
	data,
	now,
	reload,
	tools,
	queue,
}: {
	data: Detail;
	now: number;
	reload: () => Promise<void>;
	tools: ComponentChildren;
	// The review queue's place and its Next button.
	queue: ComponentChildren;
}) {
	const { pr } = data;
	const totals = useMemo(() => fileTotals(data.files), [data.files]);
	const [mark, markText] = REVIEW_MARK[pr.reviewed];
	const approvers = pr.reviewers
		.filter((r) => r.state === "APPROVED")
		.map((r) => r.login);
	const others = pr.reviewers.filter((r) => r.state !== "APPROVED");
	return (
		<header class="strip">
			<div class="strip-main">
				<div class="strip-title">
					<button type="button" class="back" onClick={goBack} title="Back (g)">
						←
					</button>
					<span class="pr-ref">
						{pr.repo}
						<span class="pr-number">#{pr.number}</span>
					</span>
					<h1>{pr.title}</h1>
				</div>
			</div>
			<div class="strip-meta">
				<span class="author">
					<img src={`https://github.com/${pr.author}.png?size=40`} alt="" />
					{pr.author}
				</span>
				<span class={`a-${pr.ageLevel}`} title={`opened ${pr.createdAt}`}>
					{ago(pr.createdAt, now)} old
				</span>
				<span class="size">
					<span class="plus">+{lines(totals.additions)}</span>{" "}
					<span class="minus">−{lines(totals.deletions)}</span>{" "}
					<span>
						{totals.files} {totals.files === 1 ? "file" : "files"}
					</span>
				</span>
				{totals.generatedFiles > 0 && (
					<span class="muted">
						{totals.generatedFiles} generated{" "}
						{totals.generatedFiles === 1 ? "file" : "files"}, ±
						{lines(totals.generatedLines)}
					</span>
				)}
				<span class="ci">
					<span class={`dot ci-${pr.ci}`} />
					{CI_TEXT[pr.ci]}
				</span>
				<span class={`r-${pr.reviewed}`}>
					{mark} {markText || "Not reviewed"}
					{approvers.length > 0 && ` by ${approvers.join(", ")}`}
				</span>
				{others.map((r) => (
					<span class="muted">
						{r.login}: {r.state.toLowerCase().replace("_", " ")}
					</span>
				))}
				{pr.labels.map((l) => (
					<span class="label" style={{ "--label": `#${l.color}` }}>
						<i class="swatch" />
						{l.name}
					</span>
				))}
				{pr.botReview && (
					<span
						class={`review-bot ${botClass(pr.botReview)}`}
						title={botTitle(data.reviewBot, pr.botReview)}
					>
						{botClass(pr.botReview) === "lgtm"
							? `✓ ${data.reviewBot} LGTM`
							: `${data.reviewBot} #${pr.botReview.n}`}
					</span>
				)}
				{pr.jiraKey &&
					(data.jiraBase ? (
						<a
							class="jira"
							href={jiraHref(data.jiraBase, pr.jiraKey)}
							target="_blank"
							rel="noopener"
						>
							{pr.jiraKey}
						</a>
					) : (
						<span class="jira">{pr.jiraKey}</span>
					))}
				<a href={pr.url} target="_blank" rel="noopener">
					GitHub ↗
				</a>
				<span class="strip-end">
					{tools}
					{data.viewer.toLowerCase() !== pr.author.toLowerCase() &&
						!pr.mergedAt && <Verdict data={data} reload={reload} />}
					{queue}
					<ThemeButton />
				</span>
			</div>
		</header>
	);
}

const ARM_MS = 5000;

const EVENT_TEXT: Record<ReviewEvent, [string, string]> = {
	APPROVE: ["Approve", "Confirm"],
	COMMENT: ["Comment", "Confirm comment"],
	REQUEST_CHANGES: ["Request changes", "Confirm request changes"],
};

// The strip's Approve button takes two clicks: the first arms it for 5
// seconds, the second posts. Enter confirms what is armed and Esc disarms
// it. The comment box's buttons post on one click.
function Verdict({
	data,
	reload,
}: {
	data: Detail;
	reload: () => Promise<void>;
}) {
	const [armed, setArmed] = useState<ReviewEvent | null>(null);
	const [boxOpen, setBoxOpen] = useState(false);
	const [body, setBody] = useState("");
	// The review being posted. Every button waits until it is done.
	const [posting, setPosting] = useState<ReviewEvent | null>(null);
	// State updates land on the next render, so a fast second click could
	// still see posting as null. The ref stops that second post.
	const inFlight = useRef(false);
	const textarea = useRef<HTMLTextAreaElement>(null);
	// The box opens on a click, so the cursor goes straight into it.
	useEffect(() => {
		if (boxOpen) textarea.current?.focus();
	}, [boxOpen]);
	const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(
		null,
	);
	// A post's result floats over the page, so it goes after a while. An
	// error stays until the next press.
	useEffect(() => {
		if (!message?.ok) return;
		const timer = setTimeout(() => setMessage(null), 4000);
		return () => clearTimeout(timer);
	}, [message]);

	useEffect(() => {
		if (!armed) return;
		const timer = setTimeout(() => setArmed(null), ARM_MS);
		return () => clearTimeout(timer);
	}, [armed]);

	const post = async (event: ReviewEvent) => {
		if (inFlight.current) return;
		inFlight.current = true;
		setArmed(null);
		setPosting(event);
		setMessage(null);
		try {
			const res = await fetch(
				`/api/pr/${data.pr.repo}/${data.pr.number}/review`,
				{
					method: "POST",
					headers: {
						"content-type": "application/json",
						"x-mission-control-token": data.csrfToken,
					},
					body: JSON.stringify({
						event,
						// The comment box holds the text, so an approval from the
						// box carries it, and the plain Approve button sends none.
						body: boxOpen ? body : "",
						commitId: data.headSha,
					}),
				},
			);
			const json = await res.json().catch(() => ({}));
			if (!res.ok) throw new Error(json.error ?? `HTTP ${res.status}`);
			setMessage({ ok: true, text: `${EVENT_TEXT[event][0]} posted` });
			setBody("");
			setBoxOpen(false);
			markReviewed(`${data.pr.repo}#${data.pr.number}`);
			await reload();
		} catch (error) {
			setMessage({ ok: false, text: (error as Error).message });
		} finally {
			inFlight.current = false;
			setPosting(null);
		}
	};

	// A button in the comment box posts at once: writing the comment was
	// the deliberate step. The strip's Approve button arms first.
	const press = (event: ReviewEvent, now = false) => {
		if (inFlight.current) return;
		if (event !== "APPROVE" && !body.trim()) {
			setMessage({ ok: false, text: "Write a comment first" });
			return;
		}
		if (now || armed === event) post(event);
		else {
			setMessage(null);
			setArmed(event);
		}
	};

	// Escape works in the comment box too; the other keys do not.
	const active = useContext(Active);
	useEffect(() => {
		if (!active) return;
		const onKey = (event: KeyboardEvent) => {
			if (event.key === "Escape") {
				// A box in the discussion deals with its own Escape.
				const target = event.composedPath()[0];
				if (target instanceof Element && target.closest(".talk-compose"))
					return;
				if (armed) setArmed(null);
				else if (boxOpen) setBoxOpen(false);
				else return;
			} else if (
				event.metaKey ||
				event.ctrlKey ||
				event.altKey ||
				isTyping(event)
			)
				return;
			else if (event.key === "Enter" && armed) press(armed);
			// A twice approves: the first arms the button, the second posts.
			else if (event.key === "A") press("APPROVE");
			else return;
			event.preventDefault();
			event.stopPropagation();
		};
		// The capture phase sees a key before a focused button, checkbox or
		// the file tree does, so the review keys work wherever focus is.
		window.addEventListener("keydown", onKey, true);
		return () => window.removeEventListener("keydown", onKey, true);
	});

	const button = (event: ReviewEvent, cls: string, now = false) => {
		const isArmed = !now && armed === event;
		return (
			<button
				type="button"
				class={isArmed ? `${cls} armed` : cls}
				disabled={posting !== null}
				onClick={() => press(event, now)}
				// The label keeps its length when armed, so the strip does not
				// move. Who it posts as shows on hover.
				title={
					isArmed
						? `${EVENT_TEXT[event][1]} as ${data.viewer} (A or Enter). Escape cancels.`
						: undefined
				}
			>
				{posting === event
					? `${EVENT_TEXT[event][0]}…`
					: isArmed
						? EVENT_TEXT[event][1]
						: EVENT_TEXT[event][0]}
			</button>
		);
	};

	return (
		<span class="verdict">
			{message && (
				<span class={message.ok ? "posted" : "refused"}>{message.text}</span>
			)}
			<button
				type="button"
				class="link"
				onClick={() => setBoxOpen(!boxOpen)}
				disabled={posting !== null}
			>
				Comment…
			</button>
			{button("APPROVE", "approve")}
			{boxOpen && (
				<div class="comment-box">
					<textarea
						rows={5}
						placeholder="Write a comment"
						value={body}
						ref={textarea}
						disabled={posting !== null}
						onInput={(e) => setBody((e.target as HTMLTextAreaElement).value)}
					/>
					<div class="row">
						{button("REQUEST_CHANGES", "changes", true)}
						{button("COMMENT", "comment", true)}
						{button("APPROVE", "approve", true)}
					</div>
				</div>
			)}
		</span>
	);
}

// Links in HTML from GitHub open in a new tab.
function useNewTabLinks(html: string) {
	const box = useRef<HTMLDivElement>(null);
	useEffect(() => {
		if (!box.current) return;
		openLinksInNewTabs(box.current);
		renderDiagrams(box.current);
	}, [html]);
	return box;
}

// Mermaid loads only when a page has a diagram, as it is large.
let mermaidLib: Promise<typeof import("mermaid").default> | null = null;
let diagrams = 0;

// GitHub leaves Mermaid diagrams to a script on its own page. A PR body has
// them as a section with the source in a pre, and a rendered file as a
// highlighted code block. A diagram that fails to render stays as source.
async function renderDiagrams(box: HTMLElement) {
	const blocks = [
		...box.querySelectorAll<HTMLElement>(
			'section[data-type="mermaid"], .highlight-source-mermaid',
		),
	];
	if (blocks.length === 0) return;
	mermaidLib ??= import("mermaid").then((m) => m.default);
	const mermaid = await mermaidLib;
	mermaid.initialize({
		startOnLoad: false,
		securityLevel: "strict",
		theme: isDark() ? "dark" : "default",
	});
	for (const block of blocks) {
		const source = block.querySelector("pre")?.textContent ?? "";
		const id = `mc-diagram-${++diagrams}`;
		try {
			const { svg } = await mermaid.render(id, source);
			const figure = document.createElement("div");
			figure.className = "diagram";
			figure.innerHTML = svg;
			block.replaceWith(figure);
		} catch {
			// Mermaid leaves its error drawing in the body.
			document.getElementById(`d${id}`)?.remove();
			block.querySelector(".js-render-enrichment-loader")?.remove();
		}
	}
}

// The description as GitHub renders it, in full. It sits at the top of the
// diff's scroll area, so it scrolls away as on GitHub. GitHub sanitizes the
// HTML, as it does on its own page.
function Description({ html }: { html: string }) {
	const box = useNewTabLinks(html);
	if (!html.trim()) return <p class="description muted">No description.</p>;
	return (
		<div
			class="description markdown-body"
			ref={box}
			// GitHub sanitized this HTML when it rendered the PR body.
			dangerouslySetInnerHTML={{ __html: html }}
		/>
	);
}

// A new Markdown file as GitHub renders it, in place of the viewer, when
// one file shows at a time. The viewer takes files and diffs only.
type Rendered = { html: string; headSha: string };

// A Markdown file that renders: any but a deleted one.
const rendersAsMarkdown = (file: PRFile | undefined): file is PRFile =>
	!!file && isMarkdown(file.path) && file.status !== "removed";

// Rendered Markdown by its request URL, which names the head commit. The
// review fetches each new Markdown file in the background when it opens,
// so the file shows at once. A failed render leaves the cache to try again.
const renders = new Map<string, Promise<Rendered>>();
const rendered = new Map<string, Rendered>();

const renderUrl = (url: string, path: string) =>
	`${url}&path=${encodeURIComponent(path)}`;

function fetchRendered(src: string): Promise<Rendered> {
	let job = renders.get(src);
	if (!job) {
		job = fetch(src).then(async (res) => {
			const json = (await res.json()) as Partial<Rendered> & {
				error?: string;
			};
			if (!res.ok) throw new Error(json.error ?? `HTTP ${res.status}`);
			const done = { html: json.html ?? "", headSha: json.headSha ?? "" };
			rendered.set(src, done);
			return done;
		});
		job.catch(() => renders.delete(src));
		renders.set(src, job);
	}
	return job;
}

function RenderedFile({
	url,
	prUrl,
	file,
	paneRef,
	reading,
	toggleReading,
	showDiff,
}: {
	url: string;
	prUrl: string;
	file: PRFile;
	paneRef: { current: HTMLDivElement | null };
	// A centred column of reading width, or the pane's full width.
	reading: boolean;
	toggleReading: () => void;
	// Back to the diff, for a changed file.
	showDiff?: () => void;
}) {
	const src = renderUrl(url, file.path);
	const [html, setHtml] = useState(() => rendered.get(src)?.html ?? null);
	const [head, setHead] = useState(() => rendered.get(src)?.headSha ?? "");
	const [error, setError] = useState<string | null>(null);
	const box = useNewTabLinks(html ?? "");
	// GitHub leaves relative links and images as written. They point into the
	// repository at the head commit on GitHub, where the reviewer's login
	// opens a private repository's files.
	useEffect(() => {
		if (!box.current || !head) return;
		const repoUrl = prUrl.replace(/\/pull\/\d+$/, "");
		const dir = file.path.split("/").slice(0, -1).join("/");
		const resolve = (ref: string, kind: "blob" | "raw") => {
			const root = `${repoUrl}/${kind}/${head}/`;
			return ref.startsWith("/")
				? new URL(ref.slice(1), root).href
				: new URL(ref, root + (dir ? `${dir}/` : "")).href;
		};
		const relative = (ref: string | null): ref is string =>
			!!ref && !ref.startsWith("#") && !/^[a-z][\w+.-]*:/i.test(ref);
		for (const link of box.current.querySelectorAll("a[href]")) {
			const ref = link.getAttribute("href");
			if (relative(ref)) link.setAttribute("href", resolve(ref, "blob"));
		}
		for (const image of box.current.querySelectorAll("img[src]")) {
			const ref = image.getAttribute("src");
			if (relative(ref)) image.setAttribute("src", resolve(ref, "raw"));
		}
	}, [html, head]);
	useEffect(() => {
		let stale = false;
		fetchRendered(src)
			.then((done) => {
				if (stale) return;
				setHead(done.headSha);
				setHtml(done.html);
			})
			.catch((e: Error) => {
				if (!stale) setError(e.message);
			});
		return () => {
			stale = true;
		};
	}, [src]);
	return (
		<div class="diff-view rendered" ref={paneRef}>
			<div class="rendered-head">
				<span class="rendered-path">{file.path}</span>
				<span class="file-meta">
					{showDiff ? (
						<span class="muted">as it is now</span>
					) : (
						<span class="added">new file, {file.additions} lines</span>
					)}
					<span class="gen">rendered</span>
				</span>
				{showDiff && (
					<button
						type="button"
						class="width-toggle"
						onClick={showDiff}
						title="Show the diff (v)"
					>
						Diff
					</button>
				)}
				<button
					type="button"
					class="width-toggle"
					onClick={toggleReading}
					title="Reading width or full width (w)"
				>
					{reading ? "Full width" : "Reading width"}
				</button>
			</div>
			{error ? (
				<p class="description error">{error}</p>
			) : html === null ? (
				<p class="description muted">Rendering…</p>
			) : (
				<div
					class="description markdown-body"
					ref={box}
					// GitHub sanitized this HTML when it rendered the file.
					dangerouslySetInnerHTML={{ __html: html }}
				/>
			)}
		</div>
	);
}

// The tree's statuses for GitHub's file statuses, other than modified.
const TREE_STATUS: Record<string, GitStatus> = {
	added: "added",
	removed: "deleted",
	renamed: "renamed",
	copied: "added",
};

// The tree's order with an API view: folders, then modules, then the files
// that keep their line diffs, each by name.
function modulesFirst(modules: Set<string>): FileTreeSortComparator {
	return (left, right) => {
		const shared = Math.min(left.segments.length, right.segments.length);
		for (let i = 0; i < shared; i++) {
			if (left.segments[i] === right.segments[i]) continue;
			const leftFolder = left.isDirectory || i < left.segments.length - 1;
			const rightFolder = right.isDirectory || i < right.segments.length - 1;
			if (leftFolder !== rightFolder) return leftFolder ? -1 : 1;
			if (!leftFolder && modules.has(left.path) !== modules.has(right.path))
				return modules.has(left.path) ? -1 : 1;
			return left.segments[i].localeCompare(right.segments[i]);
		}
		return left.segments.length - right.segments.length;
	};
}

// A module's letter in the tree. One whose API did not change gets none.
const MODULE_STATUS: Record<string, GitStatus> = {
	added: "added",
	removed: "deleted",
	modified: "modified",
};

function Diff({
	entries: all,
	prFiles,
	prUrl,
	markdownUrl,
	header,
	focus,
	onCurrent,
	openSource,
	oneFile,
	setOneFile,
	sites,
	openSite,
	siteUrl,
	openSites,
	setOpenSites,
	allSites,
	setAllSites,
	wideSites,
	talk,
	threads,
	conversation,
}: {
	entries: Entry[];
	// Every file of the pull request, also in the API view.
	prFiles: PRFile[];
	prUrl: string;
	// Renders a new Markdown file of the pull request, given its path.
	markdownUrl: string;
	header: ComponentChildren;
	// Where to open, read once when the view is made.
	focus: Focus | null;
	onCurrent: (id: string | null) => void;
	openSource: (module: ApiModule, at: "base" | "head", line: number) => void;
	// One file at a time: the viewer holds the current file only, or the
	// description alone before the first file.
	oneFile: boolean;
	setOneFile: (on: boolean) => void;
	// The call sites of the modules' declarations, or null without any.
	sites: ApiSites | null;
	openSite: (from: Focus, path: string, line: number) => void;
	siteUrl: (path: string, line: number) => string;
	// The declarations whose call sites are open, by siteKey.
	openSites: Set<string>;
	setOpenSites: (update: (old: Set<string>) => Set<string>) => void;
	// The modules that show the call sites of every declaration.
	allSites: Set<string>;
	setAllSites: (update: (old: Set<string>) => Set<string>) => void;
	// The call sites that show every line they came with.
	wideSites: Set<string>;
	// The discussion, while its switch is on and the line diff shows.
	talk: Talk | null;
	// The threads the diff shows, by file.
	threads: Map<string, Thread[]>;
	// How many entries the conversation has, or null with the discussion off.
	conversation: number | null;
}) {
	// The viewer measures this element and scrolls it with the files.
	const headerHost = useMemo(() => document.createElement("div"), []);
	const treeHost = useRef<HTMLElement>(null);
	const pick = useRef((_path: string) => {});

	// The file tree, without generated files: they start collapsed and
	// nobody reads them. A click on a file jumps to it in the diff.
	const handwritten = useMemo(() => all.filter((e) => !e.generated), [all]);
	const tree = useMemo(
		() =>
			new FileTree({
				paths: handwritten.map((e) => e.id),
				flattenEmptyDirectories: true,
				initialExpansion: "open",
				density: "compact",
				sort: handwritten.some((e) => e.module)
					? modulesFirst(
							new Set(handwritten.flatMap((e) => (e.module ? [e.id] : []))),
						)
					: "default",
				// Every file in a PR changed, so only the other statuses get a
				// letter. A module gets one when its API changed.
				gitStatus: handwritten.flatMap((e) => {
					const status = e.module
						? MODULE_STATUS[e.status]
						: TREE_STATUS[e.status];
					return status ? [{ path: e.id, status }] : [];
				}),
				// A folder's dot only repeats what its files show.
				unsafeCSS:
					'[data-item-section="git"] [data-icon-name="file-tree-icon-dot"]{display:none}',
				onSelectionChange: (paths) => {
					const path = paths.at(-1);
					if (path) pick.current(path);
				},
			}),
		[handwritten],
	);

	// The diff lists the files in the tree's order, so j and k follow it.
	// Generated files come last.
	const entries = useMemo(() => {
		const byId = new Map(all.map((e) => [e.id, e]));
		const order = tree
			.getVisibleRows(0, tree.getVisibleCount())
			.filter((row) => row.kind === "file")
			.map((row) => byId.get(row.path))
			.filter((e): e is Entry => !!e);
		const seen = new Set(order.map((e) => e.id));
		return [...order, ...all.filter((e) => !seen.has(e.id))];
	}, [tree]);

	useEffect(() => {
		if (!treeHost.current) return;
		tree.render({ containerWrapper: treeHost.current });
		return () => tree.cleanUp();
	}, [tree]);
	const root = useRef<HTMLDivElement>(null);
	const viewer = useRef<CodeView<Note> | null>(null);
	// Generated files start collapsed, and so does a module whose API did not
	// change. The item to open at a line starts open.
	const [collapsed, setCollapsed] = useState(
		() =>
			new Set(
				entries
					.filter((e) => e.generated || e.status === "unchanged")
					.filter((e) => !(focus?.line && focus.id === e.id))
					.map((e) => e.id),
			),
	);
	// The index of the current file, or -1 while the PR description at the
	// top is in view.
	const [current, setCurrent] = useState(() =>
		entries.findIndex((e) => e.id === focus?.id),
	);
	// A jump owns the current file until its scroll settles.
	const jumpedAt = useRef(0);
	const byId = useMemo(() => new Map(entries.map((e) => [e.id, e])), [entries]);
	const toggleRef = useRef((_path: string) => {});
	const openSourceRef = useRef(openSource);
	openSourceRef.current = openSource;
	const onCurrentRef = useRef(onCurrent);
	onCurrentRef.current = onCurrent;
	const oneFileRef = useRef(oneFile);
	oneFileRef.current = oneFile;
	const hasModules = useMemo(() => entries.some((e) => e.module), [entries]);

	// Per module, its declarations that are used somewhere, by the line of API
	// text that declares them, and the lines of the ones the pull request
	// changed.
	const declared = useMemo(() => {
		const found = new Map<
			string,
			{ lines: Map<number, SymbolSites>; changed: Map<number, Change> }
		>();
		for (const entry of entries) {
			if (!entry.module) continue;
			const lines = declaredLines(entry.module, sites);
			if (lines.size === 0) continue;
			found.set(entry.id, {
				lines,
				changed:
					entry.status === "unchanged"
						? new Map()
						: changedLines(entry.module, [...lines.keys()]),
			});
		}
		return found;
	}, [entries, sites]);
	// Per module, the other modules of the pull request that use it, and how
	// many files outside them do.
	const usedBy = useMemo(() => {
		const owner = new Map<string, string>();
		for (const { id, module } of entries)
			for (const path of [
				...(module?.files ?? []),
				...(module?.head?.sources ?? []),
			])
				owner.set(path, id);
		const found = new Map<string, { modules: string[]; files: number }>();
		for (const [id, { lines }] of declared) {
			const modules = new Set<string>();
			const files = new Set<string>();
			for (const symbol of lines.values())
				for (const site of symbol.sites) {
					const by = owner.get(site.file);
					if (by === id) continue;
					if (by) modules.add(by);
					else files.add(site.file);
				}
			found.set(id, { modules: [...modules].sort(), files: files.size });
		}
		return found;
	}, [entries, declared]);
	// The call-site rows a module shows: of its changed declarations, or of
	// every one. A row sits under its declaration's first line. When a diff
	// hides that line, as when a field is added deep in a long struct, the
	// row sits under the first run of changed lines instead, and names the
	// declaration.
	const rowsOf = (id: string): [number, SymbolSites, boolean][] => {
		const known = declared.get(id);
		if (!known) return [];
		const whole = allSites.has(id);
		return [...known.lines]
			.filter(([line]) => whole || known.changed.has(line))
			.map(([line, symbol]): [number, SymbolSites, boolean] => {
				const change = known.changed.get(line);
				return !whole &&
					change !== undefined &&
					change.first - line > DIFF_CONTEXT
					? [change.last, symbol, true]
					: [line, symbol, false];
			})
			.sort((a, b) => a[0] - b[0]);
	};
	// A module that opens for its call sites. The viewer keeps what is below
	// a module that grows in place, which would move the module itself out of
	// the window, so the page scrolls to it.
	const opened = useRef<string | null>(null);
	const expand = (id: string) => {
		if (collapsed.has(id)) opened.current = id;
		setCollapsed((prev) => {
			if (!prev.has(id)) return prev;
			const next = new Set(prev);
			next.delete(id);
			return next;
		});
	};
	const toggleEvery = (id: string) => {
		setAllSites((old) => {
			const next = new Set(old);
			if (next.has(id)) next.delete(id);
			else next.add(id);
			return next;
		});
		expand(id);
	};
	// Opens the call sites of a module's rows, or closes them when all are
	// open. A module without a changed declaration shows every row first.
	const toggleRows = (id: string) => {
		const keys = rowsOf(id).map(([, symbol]) => siteKey(id, symbol));
		if (keys.length === 0) return toggleEvery(id);
		setOpenSites((old) => {
			const next = new Set(old);
			const open = keys.every((key) => old.has(key));
			for (const key of keys)
				if (open) next.delete(key);
				else next.add(key);
			return next;
		});
		expand(id);
	};
	// The viewer's callbacks outlive a render, so they read these.
	const declaredRef = useRef(declared);
	declaredRef.current = declared;
	const usedByRef = useRef(usedBy);
	usedByRef.current = usedBy;
	const allSitesRef = useRef(allSites);
	allSitesRef.current = allSites;
	const toggleEveryRef = useRef(toggleEvery);
	toggleEveryRef.current = toggleEvery;
	// What each changed file's patch changed, to show call sites as diffs.
	const patchMarksByFile = useMemo(() => {
		const found = new Map<string, Marks>();
		for (const file of prFiles)
			if (file.patch) found.set(file.path, patchMarks(file.patch));
		return found;
	}, [prFiles]);
	const siteActions = useRef<SiteActions>(null as unknown as SiteActions);
	siteActions.current = {
		toggle: (note) =>
			setOpenSites((old) => {
				const next = new Set(old);
				const key = siteKey(note.id, note.symbol);
				if (next.has(key)) next.delete(key);
				else next.add(key);
				return next;
			}),
		open: (note, file, line) => {
			const known = declared.get(note.id);
			const at = [...(known?.lines ?? [])].find(
				([, symbol]) => symbol === note.symbol,
			)?.[0];
			openSite(
				{ id: note.id, line: at, side: "additions", plain: true },
				file,
				line,
			);
		},
		url: siteUrl,
		wide: wideSites,
		lines: sites?.lines ?? {},
		marks: patchMarksByFile,
	};
	// A row is drawn again only when its note is another object, so each
	// state of a row keeps one note.
	const notes = useMemo(() => new Map<string, SiteNote>(), [sites]);
	const noteOf = (id: string, symbol: SymbolSites, away = false) => {
		const open = openSites.has(siteKey(id, symbol));
		const key = `${siteKey(id, symbol)}\n${open}:${away}`;
		let note = notes.get(key);
		if (!note) {
			note = { id, symbol, open, away };
			notes.set(key, note);
		}
		return note;
	};
	// The viewer's callbacks read the discussion as it is now.
	const talkRef = useRef(talk);
	talkRef.current = talk;
	const threadsRef = useRef(threads);
	threadsRef.current = threads;
	// A file's rows of review comments: the threads that end on a line, and
	// the comment being written there. Line 0 is the file's own row.
	type TalkGroup = TalkNote & { side: DiffSide; line: number; look: string };
	const talkGroups = (entry: Entry): TalkGroup[] => {
		if (!talk || !entry.file || staysShut(entry)) return [];
		const groups = new Map<string, TalkGroup>();
		const at = (side: DiffSide, line: number) => {
			const key = `${side}:${line}`;
			let group = groups.get(key);
			if (!group) {
				group = { side, line, threads: [], draft: null, look: "" };
				groups.set(key, group);
			}
			return group;
		};
		for (const thread of threads.get(entry.id) ?? []) {
			const row = threadRow(thread);
			at(row.side, row.line).threads.push(thread);
		}
		for (const draft of talk.ui.drafts.values())
			if (draft.path === entry.id) at(draft.side, draft.line).draft = draft;
		for (const group of groups.values())
			group.look = talkLook(group.threads, group.draft, talk.ui);
		return [...groups.values()];
	};
	// A row is drawn again only when its note is another object, so a row
	// with nothing new keeps its note, and the cursor in its box.
	const talkNotes = useMemo(
		() => new Map<string, { look: string; note: TalkNote }>(),
		[],
	);
	const talkNoteOf = (id: string, group: TalkGroup): TalkNote => {
		const key = rowKey(id, group.side, group.line);
		const known = talkNotes.get(key);
		if (known?.look === group.look && known.note.draft === group.draft)
			return known.note;
		const note = { threads: group.threads, draft: group.draft };
		talkNotes.set(key, { look: group.look, note });
		return note;
	};
	// Marks lines of a file. A file shown without diff markup has one side.
	const markLines = (
		id: string,
		start: { line: number; side: DiffSide },
		end: { line: number; side: DiffSide },
	) => {
		const entry = byId.get(id);
		if (!entry) return;
		const plain = plainText(entry) !== null;
		viewer.current?.setSelectedLines({
			id,
			range: {
				start: start.line,
				side: plain ? undefined : viewerSide(start.side),
				end: end.line,
				endSide: plain ? undefined : viewerSide(end.side),
			},
		});
	};
	// Threads and comment boxes sit on a file's lines. A Markdown file that
	// shows rendered, one file at a time, has none, so all files show again.
	const leaveRendered = (id: string) => {
		const file = byId.get(id)?.file;
		if (
			oneFile &&
			rendersAsMarkdown(file) &&
			(newFileText(file) !== null || renderedPaths.has(file.path))
		)
			setOneFile(false);
	};
	// Opens a box to write a comment in: on the lines picked, or on the file
	// without any. A box already on that row takes the cursor again. `reveal`
	// scrolls to lines that may be off screen, as the c key's can be. A
	// file's own box is at its top, which is scrolled to.
	const startDraft = (
		id: string,
		range: SelectedLineRange | null,
		reveal = false,
	) => {
		const entry = byId.get(id);
		const file = entry?.file;
		if (!talk || !entry || !file || staysShut(entry)) return;
		let place: Pick<Draft, "side" | "line" | "anchor" | "cut"> = {
			side: "RIGHT",
			line: 0,
			anchor: { subject: "file" },
			cut: false,
		};
		if (range) {
			const ref = (line: number, side?: string) => ({
				line,
				side: (side === "deletions" ? "LEFT" : "RIGHT") as DiffSide,
			});
			const from = ref(range.start, range.side);
			const to = ref(range.end, range.endSide ?? range.side);
			const rows = patchRows(file.patch ?? "");
			// GitHub takes the lines of one hunk. Lines picked across two leave
			// the comment on the line the reviewer ended on.
			const whole = lineAnchor(rows, from, to);
			const anchor = whole ?? lineAnchor(rows, to, to);
			if (anchor?.subject !== "line") return;
			place = { side: anchor.side, line: anchor.line, anchor, cut: !whole };
			// The box names its lines. Lines left marked would keep the + on
			// their last line, and the next press on it would extend them.
			viewer.current?.clearSelectedLines();
		}
		const key = rowKey(file.path, place.side, place.line);
		const open = talk.ui.drafts.get(key);
		if (open?.posting) return;
		// A new object, so the row is drawn again: with the lines it is on
		// now, and with the cursor in it.
		talk.ui.drafts.set(key, {
			path: file.path,
			text: open?.text ?? "",
			posting: false,
			error: null,
			...place,
			commitId: talk.headSha,
			focus: true,
			opened: (open?.opened ?? 0) + 1,
		});
		expand(id);
		leaveRendered(id);
		if (!range || reveal)
			pendingStop.current = {
				id,
				side: place.side,
				line: place.line,
				near: true,
			};
		talk.redraw();
	};
	const startDraftRef = useRef(startDraft);
	startDraftRef.current = startDraft;
	const talkActions = useRef<TalkActions | null>(null);
	const rowActions = useMemo(() => liveActions(talkActions), []);
	talkActions.current = talk && {
		...talk.actions,
		showLines: (thread) => {
			if (thread.line !== null)
				markLines(
					thread.path,
					{
						line: thread.startLine ?? thread.line,
						side: thread.startSide ?? thread.side,
					},
					{ line: thread.line, side: thread.side },
				);
		},
	};
	// The rows with a thread that is not resolved, in the diff's order.
	const stops = useMemo(() => {
		if (!talk) return [];
		return entries.flatMap((entry): Stop[] => {
			const open = (threads.get(entry.id) ?? []).filter((t) => !t.resolved);
			if (open.length === 0 || !entry.file || staysShut(entry)) return [];
			const rows = patchRows(entry.file.patch ?? "");
			const found = new Map<string, Stop & { at: number }>();
			for (const thread of open) {
				const row = threadRow(thread);
				found.set(`${row.side}:${row.line}`, {
					id: entry.id,
					...row,
					at: row.line === 0 ? -1 : rowOf(rows, row),
				});
			}
			return [...found.values()].sort((a, b) => a.at - b.at);
		});
	}, [entries, threads, !!talk]);
	// The stop the keys last went to, or null after a jump to a file.
	const lastStop = useRef<Stop | null>(null);
	// The stop to scroll to once the viewer has its file open.
	const pendingStop = useRef<Stop | null>(null);
	const [nudge, setNudge] = useState(0);
	const goToThread = (step: 1 | -1) => {
		if (stops.length === 0) return;
		// By the row, not by its place in the list: a load can add a thread.
		const last = lastStop.current;
		const at = last
			? stops.findIndex(
					(stop) =>
						stop.id === last.id &&
						stop.side === last.side &&
						stop.line === last.line,
				)
			: -1;
		let index = (at + step + stops.length) % stops.length;
		if (at < 0) {
			// The first thread from the current file on, or the last one up to it.
			const order = stops.map((stop) =>
				entries.findIndex((e) => e.id === stop.id),
			);
			index =
				step > 0
					? Math.max(
							order.findIndex((at) => at >= current),
							0,
						)
					: order.filter((at) => at <= current).length - 1;
			if (index < 0) index = stops.length - 1;
		}
		const stop = stops[index];
		lastStop.current = stop;
		pendingStop.current = stop;
		leaveRendered(stop.id);
		setCollapsed((prev) => {
			if (!prev.has(stop.id)) return prev;
			const next = new Set(prev);
			next.delete(stop.id);
			return next;
		});
		jumpedAt.current = Date.now();
		setCurrent(entries.findIndex((e) => e.id === stop.id));
		onCurrentRef.current(stop.id);
		setNudge((n) => n + 1);
	};

	// With one file shown, a new Markdown file shows rendered.
	const shownFile = oneFile ? entries[current]?.file : undefined;
	// A new Markdown file shows rendered. A changed one shows rendered once
	// the reviewer asks, and stays so until they ask for the diff.
	const [renderedPaths, setRenderedPaths] = useState(() => new Set<string>());
	const showRendered = (path: string, on: boolean) =>
		setRenderedPaths((old) => {
			const next = new Set(old);
			if (on) next.add(path);
			else next.delete(path);
			return next;
		});
	const showRenderedRef = useRef((_path: string) => {});
	const renderedFile =
		rendersAsMarkdown(shownFile) &&
		(newFileText(shownFile) !== null || renderedPaths.has(shownFile.path))
			? shownFile
			: null;
	const pane = useRef<HTMLDivElement | null>(null);
	// Every Markdown file renders in the background as the review opens.
	useEffect(() => {
		for (const { file } of entries)
			if (rendersAsMarkdown(file))
				fetchRendered(renderUrl(markdownUrl, file.path)).catch(() => {});
	}, [entries, markdownUrl]);
	// The description and rendered Markdown read in a centred column unless
	// the reviewer chose the full width. The choice holds for every pull request.
	const [reading, setReading] = useState(() => saved("mc-reading") !== "0");
	// The key handler keeps an old render's copy of this, so it reads the
	// current state from the update.
	const toggleReading = () =>
		setReading((on) => {
			save("mc-reading", on ? "0" : "1");
			return !on;
		});

	const toggle = (path: string) =>
		setCollapsed((prev) => {
			const next = new Set(prev);
			if (next.has(path)) next.delete(path);
			else next.add(path);
			return next;
		});
	toggleRef.current = toggle;

	// Gives the viewer its options again, as when the discussion switches.
	const syncOptions = useRef(() => {});
	// One viewer for the page. Header pieces read the entry by the item's id.
	useEffect(() => {
		if (!root.current) return;
		// Header callbacks get the item as context, file or diff alike.
		type Context = { item: { id: string; collapsed?: boolean } };
		const options = (): CodeViewOptions<Note, undefined> => ({
			theme: { dark: "monokai", light: "github-light" },
			themeType: isDark() ? "dark" : "light",
			preferredHighlighter: HIGHLIGHTER,
			diffStyle: "unified",
			// An API diff holds the whole text, so the lines between its hunks
			// can open. GitHub's patches hold the hunks only.
			hunkSeparators: hasModules ? "line-info" : "metadata",
			overflow: "wrap",
			stickyHeaders: true,
			// The description's bottom margin in style.css matches this gap.
			layout: { paddingTop: 0, paddingBottom: 64, gap: 12 },
			// The library mixes a little of each diff colour into the code
			// background. A mix of 0% shows the theme's diff colours as they are.
			// A line number of API text is a link to its source.
			// The library stops sideways scrolling at the code's edge, which
			// blocks the two-finger swipe back. Lines wrap, so it can go.
			// The library puts the + over the code's first characters. With the
			// discussion on, the line number column makes room for it after the
			// number, so the + covers neither the number nor the code.
			unsafeCSS: `[data-code]{overscroll-behavior-x:auto}[data-line],[data-no-newline],[data-gutter-buffer],[data-column-number]{--mix-light:0%;--mix-dark:0%}${hasModules ? "[data-column-number]{cursor:pointer}" : ""}${talkRef.current ? "[data-column-number]{padding-right:calc(1lh + 1ch + 4px)}[data-utility-button]{margin-right:1ch}" : ""}`,
			renderCodeViewHeader: () => headerHost,
			// With the discussion on, a + beside a line opens a comment on it, a
			// drag from the + takes a range, and a click on a line number marks
			// lines for the c key.
			...(talkRef.current && {
				enableGutterUtility: true,
				enableLineSelection: true,
				// The viewer marks the lines it took once this returns, so the
				// box opens after that and unmarks them.
				onGutterUtilityClick: (range: SelectedLineRange, context: Context) =>
					queueMicrotask(() => startDraftRef.current(context.item.id, range)),
			}),
			// The call sites of a declaration, or the review comments on a
			// line, in a row under it.
			renderAnnotation: (annotation: { metadata: Note }) => {
				const note = annotation.metadata;
				if (!("threads" in note)) return siteRow(note, siteActions.current);
				const talk = talkRef.current;
				return talk ? talkRow(note, talk.ui, rowActions) : undefined;
			},
			renderHeaderPrefix: (_diff: unknown, context: Context) => {
				const entry = byId.get(context.item.id);
				// A deleted file has nothing to expand.
				if (!entry || staysShut(entry)) return null;
				const button = el(
					"button",
					"fold",
					context.item.collapsed ? "▸" : "▾",
				) as HTMLButtonElement;
				button.type = "button";
				button.title = "Collapse or expand (x)";
				button.onclick = () => toggleRef.current(context.item.id);
				return button;
			},
			renderHeaderMetadata: (_diff: unknown, context: Context) => {
				const entry = byId.get(context.item.id);
				if (!entry) return null;
				const box = el("span", "file-meta", "");
				if (entry.module) {
					const lines = entry.module.head?.lines.length ?? 0;
					if (entry.status === "added")
						box.append(el("span", "added", `new module, ${lines} lines`));
					if (entry.status === "removed")
						box.append(el("span", "removed", "deleted module"));
					if (entry.status === "unchanged")
						box.append(el("span", "muted", "No API change"));
					const used = usedByRef.current.get(entry.id);
					if (used && used.modules.length + used.files > 0) {
						const by = el("span", "used-by", "used by");
						for (const id of used.modules) {
							const link = el(
								"button",
								"link",
								id.slice(id.lastIndexOf("/") + 1),
							) as HTMLButtonElement;
							link.type = "button";
							link.title = `Go to ${id}`;
							link.onclick = () => pick.current(id);
							by.append(link);
						}
						if (used.files > 0)
							by.append(
								el(
									"span",
									"muted",
									`${used.modules.length > 0 ? "+" : ""}${count(used.files, "file")} elsewhere`,
								),
							);
						box.append(by);
					}
					if (declaredRef.current.has(entry.id)) {
						const on = allSitesRef.current.has(entry.id);
						const every = el(
							"button",
							on ? "sites-every on" : "sites-every",
							"All call sites",
						) as HTMLButtonElement;
						every.type = "button";
						every.setAttribute("aria-pressed", String(on));
						every.title =
							"Show the call sites of every declaration, not only of the changed ones (R)";
						every.onclick = () => toggleEveryRef.current(entry.id);
						box.append(every);
					}
					const tag = el("span", "gen", "API");
					tag.title = `What ${entry.module.files.join(", ")} ${entry.module.files.length === 1 ? "is" : "are"} part of. A click on a line number opens the source.`;
					box.append(tag);
					return box;
				}
				const file = entry.file as PRFile;
				if (talkRef.current && !staysShut(entry)) {
					const here = threadsRef.current.get(entry.id) ?? [];
					const open = here.filter((thread) => !thread.resolved).length;
					if (here.length > 0) {
						const tag = el(
							"span",
							open > 0 ? "talk-count open" : "talk-count",
							count(here.length, "thread"),
						);
						tag.title = `${open} not resolved`;
						box.append(tag);
					}
					const write = el(
						"button",
						"show-rendered",
						"Comment",
					) as HTMLButtonElement;
					write.type = "button";
					write.title = "Comment on the whole file (c, with no lines marked)";
					write.onclick = () => startDraftRef.current(entry.id, null);
					box.append(write);
				}
				if (file.status === "removed")
					box.append(el("span", "removed", `deleted, ${file.deletions} lines`));
				if (newFileText(file) !== null)
					box.append(el("span", "added", `new file, ${file.additions} lines`));
				else if (rendersAsMarkdown(file)) {
					const show = el(
						"button",
						"show-rendered",
						"Rendered",
					) as HTMLButtonElement;
					show.type = "button";
					show.title = "Read the file as it is now, rendered (v)";
					show.onclick = () => showRenderedRef.current(entry.id);
					box.append(show);
				}
				if (file.generated) box.append(el("span", "gen", "generated"));
				// GitHub sends no patch for a pure rename, a binary file or a
				// diff too large to send. Only the last has lines to count.
				if (file.status === "removed") {
					/* The deleted line count says it all. */
				} else if (!file.patch && file.status === "renamed" && !file.additions)
					box.append(el("span", "muted", "Renamed, no changes"));
				else if (!file.patch && file.additions + file.deletions === 0)
					box.append(el("span", "muted", "Binary file"));
				else if (!file.patch) {
					const link = el("a", "", "Too large to show, open on GitHub");
					(link as HTMLAnchorElement).href = `${prUrl}/files`;
					(link as HTMLAnchorElement).target = "_blank";
					box.append(link);
				}
				return box;
			},
			// A line number of API text opens the line's source.
			onLineNumberClick: (
				line: { lineNumber: number; annotationSide?: string },
				context: Context,
			) => {
				const module = byId.get(context.item.id)?.module;
				if (module)
					openSourceRef.current(
						module,
						line.annotationSide === "deletions" || !module.head
							? "base"
							: "head",
						line.lineNumber,
					);
			},
		});
		const view = new CodeView(options());
		view.setup(root.current);
		viewer.current = view;

		// Follow the page's light and dark switch.
		const sync = () => view.setOptions(options());
		syncOptions.current = sync;
		const media = matchMedia("(prefers-color-scheme: dark)");
		media.addEventListener("change", sync);
		const observer = new MutationObserver(sync);
		observer.observe(document.documentElement, {
			attributes: true,
			attributeFilter: ["data-theme"],
		});

		// The current file is the last one whose top has scrolled past.
		let frame = 0;
		const unsubscribe = view.subscribeToScroll((top) => {
			cancelAnimationFrame(frame);
			frame = requestAnimationFrame(() => {
				// With one file shown, the current file is the one shown.
				if (oneFileRef.current) return;
				if (Date.now() - jumpedAt.current < 400) return;
				let index = 0;
				let above = true;
				entries.forEach((e, i) => {
					const at = view.getTopForItem(e.id);
					if (at === undefined || at > top + 4) return;
					index = i;
					above = false;
				});
				setCurrent(above ? -1 : index);
				onCurrentRef.current(above ? null : (entries[index]?.id ?? null));
			});
		});
		return () => {
			cancelAnimationFrame(frame);
			unsubscribe();
			observer.disconnect();
			media.removeEventListener("change", sync);
			view.cleanUp();
			viewer.current = null;
		};
	}, [entries]);

	// The + beside a line and the marking of lines come and go with the
	// discussion. Lines marked for a comment are unmarked when it goes.
	const talkOn = !!talk;
	useEffect(() => {
		syncOptions.current();
		if (!talkOn) viewer.current?.clearSelectedLines();
	}, [talkOn]);

	// Items carry the collapsed state; a changed state bumps the version.
	const versions = useRef(new Map<string, number>());
	const diffs = useMemo(
		() =>
			new Map(
				entries
					.filter((e) => plainText(e) === null)
					.map((e) => [e.id, entryDiff(e)]),
			),
		[entries],
	);
	// The diffs that keep every line, for the modules that show the call
	// sites of every declaration.
	const wholeDiffs = useMemo(
		() => new Map<string, FileDiffMetadata>(),
		[entries],
	);
	// What an item's rows looked like, to tell when they changed.
	const drawn = useRef(new Map<string, string>());
	const focused = useRef(false);
	const wasOneFile = useRef(oneFile);
	// The file one file at a time last showed.
	const shownAlone = useRef<number | null>(null);
	useEffect(() => {
		const view = viewer.current;
		if (!view) return;
		// Before the first file, one file at a time shows the description only.
		// A rendered file leaves the viewer empty.
		const shownEntries = oneFile
			? current >= 0 && !renderedFile
				? entries.slice(current, current + 1)
				: []
			: entries;
		const items = shownEntries.map((e): CodeViewItem<Note> => {
			// A deleted file shows as its header line only.
			const isCollapsed = collapsed.has(e.id) || staysShut(e);
			const known = view.getItem(e.id);
			const rows = rowsOf(e.id).map(([lineNumber, symbol, away]) => ({
				lineNumber,
				metadata: noteOf(e.id, symbol, away),
			}));
			const whole = allSites.has(e.id) && declared.has(e.id);
			const groups = talkGroups(e);
			const talkRows = groups.map((group) => ({
				side: viewerSide(group.side),
				lineNumber: group.line,
				metadata: talkNoteOf(e.id, group),
			}));
			// The header shows who uses the module, so it is drawn again once
			// the call sites arrive. A file's header counts its threads.
			const look = `${whole}:${declared.has(e.id)}:${rows.map((row) => `${row.lineNumber}${row.metadata.open}`).join()}:${talkOn}:${(threads.get(e.id) ?? []).map((t) => t.resolved).join()}:${groups.map((group) => `${group.side}${group.line}=${group.look}`).join("|")}`;
			let version = versions.current.get(e.id) ?? 0;
			if (
				known &&
				(known.collapsed !== isCollapsed || drawn.current.get(e.id) !== look)
			)
				version++;
			versions.current.set(e.id, version);
			drawn.current.set(e.id, look);
			// A new file reads as a file, as in codediff.nvim, not as a wall
			// of added lines.
			const text = plainText(e);
			if (text !== null)
				return {
					id: e.id,
					type: "file",
					file: { name: e.id, contents: text, lang: e.module?.language },
					annotations: [
						...rows,
						...talkRows.map(({ lineNumber, metadata }) => ({
							lineNumber,
							metadata,
						})),
					],
					collapsed: isCollapsed,
					version,
				};
			let fileDiff = diffs.get(e.id) as FileDiffMetadata;
			if (whole) {
				fileDiff = wholeDiffs.get(e.id) ?? entryDiff(e, true);
				wholeDiffs.set(e.id, fileDiff);
			}
			return {
				id: e.id,
				type: "diff",
				fileDiff,
				annotations: [
					...rows.map((row) => ({ ...row, side: "additions" as const })),
					...talkRows,
				],
				collapsed: isCollapsed,
				version,
			};
		});
		view.setItems(items);
		// The thread the keys went to, once its file is open.
		const stop = pendingStop.current;
		pendingStop.current = null;
		const showStop = () => {
			if (!stop) return;
			jumpedAt.current = Date.now();
			if (stop.line === 0)
				view.scrollTo({
					type: "item",
					id: stop.id,
					align: "start",
					behavior: "instant",
				});
			else
				view.scrollTo({
					type: "line",
					id: stop.id,
					lineNumber: stop.line,
					side:
						items.find((item) => item.id === stop.id)?.type === "diff"
							? viewerSide(stop.side)
							: undefined,
					align: stop.near ? "nearest" : "center",
					behavior: "instant",
				});
		};
		const left = wasOneFile.current && !oneFile;
		wasOneFile.current = oneFile;
		if (oneFile) {
			// Each file starts at its top. A change to the file on screen, such
			// as a row of call sites that opens, keeps the place.
			if (shownAlone.current !== current) {
				jumpedAt.current = Date.now();
				view.scrollTo({ type: "position", position: 0, behavior: "instant" });
			}
			shownAlone.current = current;
			showStop();
			return;
		}
		shownAlone.current = null;
		if (opened.current) {
			jumpedAt.current = Date.now();
			view.scrollTo({
				type: "item",
				id: opened.current,
				align: "start",
				behavior: "instant",
			});
			opened.current = null;
		}
		if (left && !stop) {
			// Back to all files, at the file that was shown.
			jumpedAt.current = Date.now();
			const entry = entries[current];
			view.scrollTo(
				entry
					? { type: "item", id: entry.id, align: "start", behavior: "instant" }
					: { type: "position", position: 0, behavior: "instant" },
			);
			return;
		}
		showStop();
		// The description takes the code's background in dark mode. The diff
		// library sets that colour inside each file's shadow root, out of
		// reach of the page's CSS, so it is copied out once a file renders.
		requestAnimationFrame(() => {
			const file = root.current?.querySelector("diffs-container");
			const bg = file
				? getComputedStyle(file).getPropertyValue("--diffs-dark-bg").trim()
				: "";
			// The rendered Markdown pane, beside the viewer, reads it too.
			if (bg)
				root.current?.parentElement?.style.setProperty("--code-dark-bg", bg);
		});
		if (focused.current || !focus || !byId.has(focus.id)) return;
		focused.current = true;
		jumpedAt.current = Date.now();
		onCurrentRef.current(focus.id);
		if (focus.line === undefined)
			view.scrollTo({
				type: "item",
				id: focus.id,
				align: "start",
				behavior: "instant",
			});
		else {
			// A file shown without diff markup has one side only.
			const side =
				items.find((item) => item.id === focus.id)?.type === "diff"
					? focus.side
					: undefined;
			view.scrollTo({
				type: "line",
				id: focus.id,
				lineNumber: focus.line,
				side,
				align: "center",
				behavior: "instant",
			});
			if (!focus.plain)
				view.setSelectedLines({
					id: focus.id,
					range: { start: focus.line, end: focus.line, side },
				});
		}
	}, [
		entries,
		collapsed,
		oneFile,
		oneFile ? current : null,
		declared,
		openSites,
		allSites,
		talkOn,
		talk?.tick,
		threads,
		nudge,
	]);

	// The conversation sits under the description, at the top of the diff.
	const showConversation = () => {
		if (oneFile) {
			setCurrent(-1);
			onCurrentRef.current(null);
		}
		// With one file shown, the description comes back into the page first.
		const go = (tries: number) =>
			requestAnimationFrame(() => {
				const section = headerHost.querySelector(".conversation");
				if (section && section.getBoundingClientRect().height > 0)
					section.scrollIntoView({ block: "start" });
				else if (tries > 0) go(tries - 1);
			});
		go(10);
	};

	const jump = (index: number) => {
		// The thread keys start again from the file jumped to.
		lastStop.current = null;
		if (oneFile) {
			// The viewer shows the new file when the items change.
			if (index >= entries.length) return;
			setCurrent(Math.max(index, -1));
			onCurrentRef.current(entries[index]?.id ?? null);
			return;
		}
		if (index < 0) {
			setCurrent(-1);
			onCurrentRef.current(null);
			jumpedAt.current = Date.now();
			viewer.current?.scrollTo({
				type: "position",
				position: 0,
				behavior: "instant",
			});
			return;
		}
		const entry = entries[index];
		if (!entry) return;
		setCurrent(index);
		onCurrentRef.current(entry.id);
		jumpedAt.current = Date.now();
		viewer.current?.scrollTo({
			type: "item",
			id: entry.id,
			align: "start",
			behavior: "instant",
		});
	};

	// A Markdown file, rendered, shows one file at a time.
	showRenderedRef.current = (path: string) => {
		const index = entries.findIndex((e) => e.id === path);
		if (index < 0) return;
		showRendered(path, true);
		if (!oneFile) setOneFile(true);
		setCurrent(index);
		onCurrentRef.current(path);
	};

	pick.current = (path: string) => {
		const index = entries.findIndex((e) => e.id === path);
		if (index >= 0 && index !== current) jump(index);
	};

	// The tree selects the current file and keeps it in view.
	useEffect(() => {
		const path = entries[current]?.id;
		for (const other of tree.getSelectedPaths())
			if (other !== path) tree.getItem(other)?.deselect();
		if (!path) return;
		const item = tree.getItem(path);
		if (item && !item.isSelected()) item.select();
		tree.scrollToPath(path, { focus: false, offset: "nearest" });
	}, [current, tree]);

	const active = useContext(Active);
	useEffect(() => {
		if (!active) return;
		const onKey = (event: KeyboardEvent) => {
			if (event.metaKey || event.ctrlKey || event.altKey || isTyping(event))
				return;
			// Space and Tab show the next file, and Shift the one before. Either
			// turns on one file at a time.
			if (event.key === " " || event.key === "Tab") {
				const next = Math.min(
					Math.max(current + (event.shiftKey ? -1 : 1), -1),
					entries.length - 1,
				);
				if (!oneFile) setOneFile(true);
				setCurrent(next);
				onCurrentRef.current(entries[next]?.id ?? null);
			} else if (event.key === "f") setOneFile(!oneFile);
			// Home and End work without a click in the diff first.
			else if (event.key === "Home") jump(-1);
			else if (event.key === "End") {
				const box = pane.current ?? root.current;
				box?.scrollTo({ top: box.scrollHeight });
			} else if (event.key === "j")
				jump(Math.min(current + 1, entries.length - 1));
			else if (event.key === "k") jump(Math.max(current - 1, -1));
			else if (event.key === "x") {
				const entry = entries[current];
				if (entry) toggle(entry.id);
			} else if (event.key === "w") toggleReading();
			else if (event.key === "v") {
				// A changed Markdown file switches between diff and rendered.
				const file = entries[current]?.file;
				if (!rendersAsMarkdown(file) || newFileText(file) !== null) return;
				if (oneFile && renderedPaths.has(file.path))
					showRendered(file.path, false);
				else showRenderedRef.current(file.path);
			} else if (event.key === "g") goBack();
			else if (event.key === "c" && talk) {
				// On the lines marked, else on the current file.
				const marked = viewer.current?.getSelectedLines();
				if (marked) startDraft(marked.id, marked.range, true);
				else if (entries[current]) startDraft(entries[current].id, null);
				else return;
			} else if ((event.key === "t" || event.key === "T") && talk)
				goToThread(event.key === "t" ? 1 : -1);
			else if (
				event.key === "Escape" &&
				talk &&
				viewer.current?.getSelectedLines()
			)
				viewer.current.clearSelectedLines();
			else if (
				(event.key === "r" || event.key === "R") &&
				declared.has(entries[current]?.id)
			) {
				if (event.key === "r") toggleRows(entries[current].id);
				else toggleEvery(entries[current].id);
			} else return;
			event.preventDefault();
			// The file tree gets no copy of a key the review used.
			event.stopPropagation();
		};
		// The capture phase sees a key before a focused button, checkbox or
		// the file tree does, so the review keys work wherever focus is.
		window.addEventListener("keydown", onKey, true);
		return () => window.removeEventListener("keydown", onKey, true);
	}, [
		current,
		entries,
		oneFile,
		active,
		declared,
		allSites,
		renderedPaths,
		talk,
		stops,
	]);

	return (
		<div
			class={[
				"review-body",
				hasModules && "api-view",
				reading && "reading-width",
			]
				.filter(Boolean)
				.join(" ")}
		>
			<div class="file-side">
				{/* The description, as a row above the files: it shows first. */}
				<button
					type="button"
					class={current < 0 ? "desc-row on" : "desc-row"}
					aria-pressed={current < 0}
					onClick={() => jump(-1)}
				>
					Description
				</button>
				{conversation !== null && (
					<button
						type="button"
						class="desc-row talk-row"
						onClick={showConversation}
						title="The pull request's comments and reviews, under the description"
					>
						Conversation
						{conversation > 0 && <span class="count">{conversation}</span>}
					</button>
				)}
				<nav class="file-list" ref={treeHost} />
			</div>
			<div class="diff-view" ref={root} hidden={!!renderedFile} />
			{renderedFile && (
				<RenderedFile
					key={renderedFile.path}
					url={markdownUrl}
					prUrl={prUrl}
					file={renderedFile}
					paneRef={pane}
					reading={reading}
					toggleReading={toggleReading}
					showDiff={
						newFileText(renderedFile) === null
							? () => showRendered(renderedFile.path, false)
							: undefined
					}
				/>
			)}
			{createPortal(oneFile && current >= 0 ? null : header, headerHost)}
		</div>
	);
}

// Serves the mission control page and the team's open pull requests as JSON.
// The mission-control command (cli.ts) runs it behind portless, which sets PORT.
import { readFileSync } from "node:fs";
import { homedir } from "node:os";
import { join } from "node:path";
import type { ApiSites, ApiView } from "./api/languages.ts";
import { apiSites } from "./api/sites.ts";
import type { Repo } from "./api/sources.ts";
import { apiView, buildGoHelper, CACHE_DIR } from "./api/view.ts";
import {
	type Client,
	caseless,
	client,
	fileAt,
	gitattributes,
	mergeBase,
	mergedPRs,
	openPRs,
	postComment,
	postReview,
	prFiles,
	pullRequest,
	renderMarkdown,
	reviewThreads,
	teamMembers,
	timeline,
	viewerLogin,
} from "./github.ts";
import index from "./index.html";
import {
	botName,
	checkCommentWrite,
	checkReviewWrite,
	type Discussion,
	isGenerated,
	isMarkdown,
	newFileText,
	type PR,
	type PRFile,
	parseGitattributes,
	toPR,
	toThread,
	toTimeline,
} from "./model.ts";

const CACHE_MS = 2 * 60 * 1000;
const DAY_MS = 24 * 60 * 60 * 1000;
const MEMBERS_MS = DAY_MS;
// Without a window of days, the merged list goes back this many days.
const MERGED_MAX_DAYS = 30;
// Changed files of the pull requests opened lately, by head commit.
const FILES_KEPT = 30;

function workConfig(key: string): string[] {
	const out = Bun.spawnSync(["work-config", key], { stderr: "pipe" });
	// Exit 1 means not configured; anything else is a config that exists but
	// cannot be read, which must not pass for a missing setting.
	if (out.exitCode === 1) return [];
	if (out.exitCode !== 0)
		throw new Error(
			out.stderr.toString().trim() || `work-config ${key} failed`,
		);
	return out.stdout.toString().split("\n").filter(Boolean);
}

const [teamSetting] = workConfig("github.review_team");
if (!teamSetting?.includes("/"))
	throw new Error(
		"Set github.review_team (org/team) in the work config; see work-config --path.",
	);
const [org, team] = teamSetting.split("/");
const readyLabel = workConfig("github.review_label")[0] ?? "ready-for-review";
const jiraBase = workConfig("jira.browse_url")[0] ?? "";
const jiraProjects = workConfig("jira.projects");
// The HTML comment a review bot writes into its PR comments, such as
// `bot:review`. Without it, the page shows no review bot.
const reviewMarker = workConfig("mission_control.review_marker")[0] ?? "";
const reviewBot = botName(reviewMarker);
// Team members who do not open pull requests, such as a manager.
const skipMembers = new Set(
	workConfig("mission_control.skip_members").map((m) => m.toLowerCase()),
);

// A dedicated token wins. Otherwise reuse gh's login. The token stays in
// this process's memory and is never written or logged.
function token(): string {
	const own = Bun.env.MISSION_CONTROL_GITHUB_TOKEN;
	if (own) return own;
	const out = Bun.spawnSync(["gh", "auth", "token"], { stderr: "ignore" });
	const value = out.stdout.toString().trim();
	if (out.exitCode !== 0 || !value)
		throw new Error("gh is not logged in; run gh auth login");
	return value;
}

// The page sends this back on every write. Only a page this server served
// can read it, because the server never answers cross-origin requests.
const csrfToken = Buffer.from(
	crypto.getRandomValues(new Uint8Array(32)),
).toString("hex");

let viewer: string | null = null;

async function whoAmI(): Promise<string> {
	viewer ??= await viewerLogin(client(token()));
	return viewer;
}

type Snapshot = {
	fetchedAt: string;
	members: string[];
	prs: PR[];
};

let members: { list: string[]; at: number } | null = null;

// The list asks for one kind of pull request over one window of days, and
// the server fetches only that. Open pull requests are counted from when
// they were opened, merged ones from when they were merged. Without days,
// all open pull requests load, and merged ones from the last
// MERGED_MAX_DAYS. Each kind and window has its own cache.
type Kind = "open" | "merged";
type List = {
	last: Snapshot | null;
	error: string | null;
	inflight: Promise<void> | null;
};
const lists = new Map<string, List>();

async function teamList(gh: Client): Promise<string[]> {
	if (!members || Date.now() - members.at > MEMBERS_MS)
		members = {
			list: (await teamMembers(gh, org, team)).filter(
				(m) => !skipMembers.has(m.toLowerCase()),
			),
			at: Date.now(),
		};
	return members.list;
}

async function refresh(list: List, kind: Kind, days: number | null) {
	const gh = client(token());
	// The list's review queue skips pull requests the viewer has reviewed.
	const [team] = await Promise.all([teamList(gh), whoAmI()]);
	const now = Date.now();
	const window = kind === "merged" ? (days ?? MERGED_MAX_DAYS) : days;
	const since =
		window === null
			? null
			: new Date(now - window * DAY_MS).toISOString().slice(0, 10);
	const raw = (
		await Promise.all(
			team.map((login) =>
				kind === "merged"
					? mergedPRs(gh, org, login, since as string)
					: openPRs(gh, org, login, since),
			),
		)
	).flat();
	list.last = {
		fetchedAt: new Date(now).toISOString(),
		members: team,
		prs: raw
			.map((pr) => toPR(pr, { readyLabel, jiraProjects, reviewMarker, now }))
			.sort(
				(a, b) =>
					caseless(a.author, b.author) ||
					Date.parse(a.createdAt) - Date.parse(b.createdAt),
			),
	};
	list.error = null;
}

async function snapshot(fresh: boolean, kind: Kind, days: number | null) {
	const key = `${kind}:${days ?? "all"}`;
	let list = lists.get(key);
	if (!list) {
		list = { last: null, error: null, inflight: null };
		lists.set(key, list);
	}
	const age = list.last
		? Date.now() - Date.parse(list.last.fetchedAt)
		: Infinity;
	if (fresh || age > CACHE_MS) {
		const target = list;
		target.inflight ??= refresh(target, kind, days)
			.catch((error: Error) => {
				target.error = error.message;
				console.error(`mission-control: ${error.message}`);
			})
			.finally(() => {
				target.inflight = null;
			});
		// Old data answers at once while the refresh runs. The page polls,
		// so it gets the new data on its next load. Refresh waits.
		if (fresh || !list.last) await target.inflight;
	}
	return {
		...(list.last ?? { fetchedAt: null, members: [], prs: [] }),
		error: list.error,
		viewer: viewer ?? "",
		readyLabel,
		jiraBase,
		reviewBot,
		csrfToken,
	};
}

// The window of days the page asks for: a whole number from 1 to 365, or
// null for no window.
function daysParam(value: string | null): number | null {
	const days = Number(value);
	return value && Number.isInteger(days) && days >= 1 && days <= 365
		? days
		: null;
}

// The review page asks for the files and for the API view at once, so a
// list in the making is here too.
const filesCache = new Map<string, Promise<PRFile[]>>();

function changedFiles(
	secret: string,
	repo: string,
	number: number,
	sha: string,
): Promise<PRFile[]> {
	const key = `${repo}#${number}@${sha}`;
	const hit = filesCache.get(key);
	if (hit) return hit;
	const files = (async () => {
		const [raw, attributes] = await Promise.all([
			prFiles(secret, org, repo, number),
			gitattributes(secret, org, repo, sha),
		]);
		const rules = parseGitattributes(attributes);
		return raw.map((f) => {
			const file = {
				path: f.filename,
				prevPath: f.previous_filename ?? null,
				status: f.status,
				additions: f.additions,
				deletions: f.deletions,
				patch: f.patch ?? null,
			};
			return { ...file, generated: isGenerated(file, rules) };
		});
	})();
	filesCache.set(key, files);
	files.catch(() => filesCache.delete(key));
	if (filesCache.size > FILES_KEPT)
		filesCache.delete(filesCache.keys().next().value as string);
	return files;
}

const REPO_NAME = /^[\w.-]+$/;

function prNumber(repo: string, numberText: string): number | null {
	const number = Number(numberText);
	return REPO_NAME.test(repo) && Number.isSafeInteger(number) && number > 0
		? number
		: null;
}

// The review page asks for a pull request and for its API view at once.
// Both read the pull request, and the second waits for the first's answer.
const prLookups = new Map<string, ReturnType<typeof pullRequest>>();

function lookUp(secret: string, repo: string, number: number) {
	const key = `${repo}#${number}`;
	let lookup = prLookups.get(key);
	if (!lookup) {
		lookup = pullRequest(client(secret), org, repo, number).finally(() =>
			prLookups.delete(key),
		);
		prLookups.set(key, lookup);
	}
	return lookup;
}

async function prDetail(repo: string, numberText: string) {
	const number = prNumber(repo, numberText);
	if (!number)
		return Response.json({ error: "Bad pull request" }, { status: 400 });
	const secret = token();
	const raw = await lookUp(secret, repo, number);
	if (!raw)
		return Response.json({ error: "Pull request not found" }, { status: 404 });
	const files = await changedFiles(secret, repo, number, raw.headRefOid);
	return Response.json({
		pr: toPR(raw, {
			readyLabel,
			jiraProjects,
			reviewMarker,
			now: Date.now(),
		}),
		// GitHub renders and sanitizes the Markdown, as on its own page.
		bodyHTML: raw.bodyHTML,
		headSha: raw.headRefOid,
		files,
		jiraBase,
		reviewBot,
		viewer: await whoAmI(),
		csrfToken,
	});
}

// New Markdown files as GitHub renders them, by repository, head commit and
// path. A render in the making is here too.
const markdownCache = new Map<string, Promise<string>>();

async function prMarkdown(repo: string, numberText: string, path: string) {
	const number = prNumber(repo, numberText);
	if (!number)
		return Response.json({ error: "Bad pull request" }, { status: 400 });
	const secret = token();
	const raw = await lookUp(secret, repo, number);
	if (!raw)
		return Response.json({ error: "Pull request not found" }, { status: 404 });
	const head = raw.headRefOid;
	const key = `${repo}@${head}:${path}`;
	let html = markdownCache.get(key);
	if (!html) {
		const files = await changedFiles(secret, repo, number, head);
		const file = files.find((f) => f.path === path);
		if (!file || !isMarkdown(path) || file.status === "removed")
			return Response.json(
				{ error: "No Markdown file at this path in this pull request" },
				{ status: 404 },
			);
		// A new file's text is in its patch. A changed file is read at the head.
		const text =
			newFileText(file) ?? (await fileAt(secret, org, repo, path, head));
		html = renderMarkdown(secret, org, repo, text);
		markdownCache.set(key, html);
		html.catch(() => markdownCache.delete(key));
		if (markdownCache.size > FILES_KEPT)
			markdownCache.delete(markdownCache.keys().next().value as string);
	}
	return Response.json({ html: await html, headSha: head });
}

// API views of the pull requests opened lately. A view in the making is
// here too, so a second request waits for the first.
const apiCache = new Map<string, Promise<ApiView>>();
// Their call sites, kept the same way.
const sitesCache = new Map<string, Promise<ApiSites>>();

type ViewOptions = { comments: boolean; private: boolean };
type LookedUp = NonNullable<Awaited<ReturnType<typeof lookUp>>>;

// Where the sources of a repository are read from.
const sourceRepo = (secret: string, repo: string): Repo => ({
	dir: join(CACHE_DIR, "repos", `${repo}.git`),
	url: `https://github.com/${org}/${repo}.git`,
	auth: `Basic ${btoa(`x-access-token:${secret}`)}`,
});

// Keeps an answer in the making under a key, and the cache within its size.
function cached<T>(
	cache: Map<string, Promise<T>>,
	key: string,
	make: () => Promise<T>,
): Promise<T> {
	let value = cache.get(key);
	if (!value) {
		value = make();
		cache.set(key, value);
		// A failed answer is made again on the next request.
		value.catch(() => cache.delete(key));
		if (cache.size > FILES_KEPT)
			cache.delete(cache.keys().next().value as string);
	}
	return value;
}

function viewOf(
	secret: string,
	repo: string,
	number: number,
	raw: LookedUp,
	options: ViewOptions,
): Promise<ApiView> {
	const head = raw.headRefOid;
	return cached(
		apiCache,
		`${repo}@${raw.baseRefOid}...${head}:${options.comments}:${options.private}`,
		async () => {
			const [files, base] = await Promise.all([
				changedFiles(secret, repo, number, head),
				mergeBase(secret, org, repo, raw.baseRefOid, head),
			]);
			return apiView(sourceRepo(secret, repo), base, head, files, options);
		},
	);
}

async function prApi(repo: string, numberText: string, options: ViewOptions) {
	const number = prNumber(repo, numberText);
	if (!number)
		return Response.json({ error: "Bad pull request" }, { status: 400 });
	const secret = token();
	const raw = await lookUp(secret, repo, number);
	if (!raw)
		return Response.json({ error: "Pull request not found" }, { status: 404 });
	return Response.json(await viewOf(secret, repo, number, raw, options));
}

// Where the declarations of the pull request's modules are used.
async function prSites(repo: string, numberText: string) {
	const number = prNumber(repo, numberText);
	if (!number)
		return Response.json({ error: "Bad pull request" }, { status: 400 });
	const secret = token();
	const raw = await lookUp(secret, repo, number);
	if (!raw)
		return Response.json({ error: "Pull request not found" }, { status: 404 });
	const head = raw.headRefOid;
	const sites = cached(
		sitesCache,
		`${repo}@${raw.baseRefOid}...${head}`,
		async () => {
			// Every declaration, so the answer holds for either setting of the
			// page.
			const [view, files] = await Promise.all([
				viewOf(secret, repo, number, raw, { comments: false, private: true }),
				changedFiles(secret, repo, number, head),
			]);
			return apiSites(
				sourceRepo(secret, repo),
				head,
				view.modules,
				files.map((file) => file.path),
			);
		},
	);
	return Response.json(await sites);
}

// Open pages, which a command can tell to show a pull request.
const pages = new Set<ReadableStreamDefaultController<string>>();

function events(req: Request, bun: { timeout(req: Request, s: number): void }) {
	// The stream stays open for as long as the page does.
	bun.timeout(req, 0);
	let page: ReadableStreamDefaultController<string>;
	const stream = new ReadableStream<string>({
		start(controller) {
			page = controller;
			pages.add(page);
			controller.enqueue(": open\n\n");
		},
		cancel() {
			pages.delete(page);
		},
	});
	return new Response(stream, {
		headers: {
			"content-type": "text/event-stream",
			"cache-control": "no-cache",
		},
	});
}

// Shows a pull request in every open page, from the command line. A page
// on another site cannot send JSON here: the browser would ask first, and
// the route answers POST only.
async function openInPages(req: Request) {
	if (req.headers.get("content-type") !== "application/json")
		return Response.json({ error: "Send JSON" }, { status: 415 });
	const asked = (await req.json().catch(() => ({}))) as {
		repo?: string;
		number?: number;
	};
	const repo = asked.repo ?? "";
	const number = prNumber(repo, String(asked.number));
	if (!number)
		return Response.json({ error: "Bad pull request" }, { status: 400 });
	const message = `event: show\ndata: /pr/${repo}/${number}\n\n`;
	for (const page of pages) {
		try {
			page.enqueue(message);
		} catch {
			pages.delete(page);
		}
	}
	return Response.json({ pages: pages.size });
}

// Opens a web address in the default browser, for links in the page. An
// app window would open them in its own browser instead. Like /api/open, it
// takes JSON only, so a page on another site cannot call it.
async function openUrl(req: Request) {
	if (req.headers.get("content-type") !== "application/json")
		return Response.json({ error: "Send JSON" }, { status: 415 });
	const asked = (await req.json().catch(() => ({}))) as { url?: string };
	let url: URL;
	try {
		url = new URL(asked.url ?? "");
	} catch {
		return Response.json({ error: "Bad address" }, { status: 400 });
	}
	if (url.protocol !== "https:" && url.protocol !== "http:")
		return Response.json({ error: "Web addresses only" }, { status: 400 });
	const opener = process.platform === "darwin" ? "open" : "xdg-open";
	const code = await Bun.spawn([opener, url.href], {
		stdio: ["ignore", "ignore", "ignore"],
	}).exited;
	return code === 0
		? Response.json({ ok: true })
		: Response.json({ error: `${opener} failed` }, { status: 502 });
}

// The origins the page runs on: the portless URL and the server's own.
function pageOrigins(): string[] {
	const origins = [server.url.origin];
	if (Bun.env.PORTLESS_URL) origins.push(new URL(Bun.env.PORTLESS_URL).origin);
	return origins;
}

async function postPRReview(req: Request, repo: string, numberText: string) {
	const number = prNumber(repo, numberText);
	if (!number)
		return Response.json({ error: "Bad pull request" }, { status: 400 });
	let request: unknown = null;
	try {
		request = await req.json();
	} catch {
		/* checkReviewWrite refuses a missing request. */
	}
	const secret = token();
	const gh = client(secret);
	const [raw, team, me] = await Promise.all([
		pullRequest(gh, org, repo, number),
		teamList(gh),
		whoAmI(),
	]);
	if (!raw)
		return Response.json({ error: "Pull request not found" }, { status: 404 });
	const verdict = checkReviewWrite({
		contentType: req.headers.get("content-type"),
		origin: req.headers.get("origin"),
		token: req.headers.get("x-mission-control-token"),
		request,
		expectedToken: csrfToken,
		allowedOrigins: pageOrigins(),
		viewer: me,
		members: team,
		author: raw.author?.login ?? "",
		headSha: raw.headRefOid,
	});
	const where = `${repo}#${number}`;
	if (!verdict.ok) {
		console.log(`mission-control: review ${where} refused: ${verdict.reason}`);
		return Response.json({ error: verdict.reason }, { status: verdict.status });
	}
	const result = await postReview(secret, org, repo, number, verdict);
	const ok = result.status >= 200 && result.status < 300;
	console.log(
		`mission-control: review ${where} ${verdict.event}: ${ok ? "posted" : `GitHub HTTP ${result.status}`}`,
	);
	if (!ok)
		return Response.json(
			{ error: result.message ?? `GitHub HTTP ${result.status}` },
			{ status: 502 },
		);
	// The list shows review state, so refresh it for the next visit.
	for (const key of lists.keys()) {
		const [kind, days] = key.split(":");
		if (kind === "open") void snapshot(true, "open", daysParam(days));
	}
	return Response.json({ state: result.state });
}

// The review comments on the diff and the conversation, read anew on every
// request: the page asks only while its discussion is switched on.
async function prDiscussion(repo: string, numberText: string) {
	const number = prNumber(repo, numberText);
	if (!number)
		return Response.json({ error: "Bad pull request" }, { status: 400 });
	const secret = token();
	const gh = client(secret);
	// First, since GitHub answers a question about a missing pull request
	// with an error.
	const raw = await lookUp(secret, repo, number);
	if (!raw)
		return Response.json({ error: "Pull request not found" }, { status: 404 });
	const [threads, entries] = await Promise.all([
		reviewThreads(gh, org, repo, number),
		timeline(gh, org, repo, number),
	]);
	if (!entries)
		return Response.json({ error: "Pull request not found" }, { status: 404 });
	const discussion: Discussion = {
		headSha: raw.headRefOid,
		threads: threads.map(toThread),
		timeline: toTimeline(entries),
	};
	return Response.json(discussion);
}

async function postPRComment(req: Request, repo: string, numberText: string) {
	const number = prNumber(repo, numberText);
	if (!number)
		return Response.json({ error: "Bad pull request" }, { status: 400 });
	let request: unknown = null;
	try {
		request = await req.json();
	} catch {
		/* checkCommentWrite refuses a missing request. */
	}
	const secret = token();
	const gh = client(secret);
	const [raw, me] = await Promise.all([
		pullRequest(gh, org, repo, number),
		whoAmI(),
	]);
	if (!raw)
		return Response.json({ error: "Pull request not found" }, { status: 404 });
	const author = raw.author?.login ?? "";
	const verdict = checkCommentWrite({
		contentType: req.headers.get("content-type"),
		origin: req.headers.get("origin"),
		token: req.headers.get("x-mission-control-token"),
		request,
		expectedToken: csrfToken,
		allowedOrigins: pageOrigins(),
		viewer: me,
		// The viewer's own pull request needs no team to comment on.
		members: caseless(author, me) === 0 ? [] : await teamList(gh),
		author,
		headSha: raw.headRefOid,
	});
	const where = `${repo}#${number}`;
	if (!verdict.ok) {
		console.log(`mission-control: comment ${where} refused: ${verdict.reason}`);
		return Response.json({ error: verdict.reason }, { status: verdict.status });
	}
	const result = await postComment(secret, org, repo, number, verdict.comment);
	const ok = result.status >= 200 && result.status < 300;
	console.log(
		`mission-control: comment ${where} ${verdict.comment.kind}: ${ok ? "posted" : `GitHub HTTP ${result.status}`}`,
	);
	if (!ok)
		return Response.json(
			{ error: result.message ?? `GitHub HTTP ${result.status}` },
			{ status: 502 },
		);
	return Response.json({ ok: true });
}

// The page takes its colours from blueprint's palette in the dotfiles theme,
// so it follows the same light and dark scheme as the explainers. The diff
// view takes the theme's diff colours in dark mode and blueprint's add and
// delete colours in light mode.
type Theme = {
	diff?: Record<string, Record<string, string>>;
	applications?: { blueprint?: Record<string, Record<string, string>> };
};

function diffVars(theme: Theme, mode: "light" | "dark"): string {
	const vars: Record<string, string | undefined> = {};
	if (mode === "dark") {
		const { added, removed, changed } = theme.diff ?? {};
		Object.assign(vars, {
			"addition-color-override": added?.foreground,
			"bg-addition-override": added?.lineBackground,
			"bg-addition-emphasis-override": added?.emphasisBackground,
			"bg-addition-number-override": added?.dimBackground,
			"deletion-color-override": removed?.foreground,
			"bg-deletion-override": removed?.lineBackground,
			"bg-deletion-emphasis-override": removed?.emphasisBackground,
			"bg-deletion-number-override": removed?.dimBackground,
			"modified-color-override": changed?.foreground,
		});
	} else {
		const light = theme.applications?.blueprint?.light ?? {};
		Object.assign(vars, {
			"addition-color-override": light.add,
			"bg-addition-override": light["add-bg"],
			"bg-addition-number-override": light["add-bg"],
			"deletion-color-override": light.del,
			"bg-deletion-override": light["del-bg"],
			"bg-deletion-number-override": light["del-bg"],
		});
	}
	return Object.entries(vars)
		.filter(([, value]) => value)
		.map(([key, value]) => `--diffs-${key}:${value};`)
		.join("");
}

function themeCSS(): string {
	for (const file of [
		join(import.meta.dir, "../nix/themes/monokai.json"),
		join(
			Bun.env.XDG_CONFIG_HOME || join(homedir(), ".config"),
			"dotfiles/theme.json",
		),
	]) {
		try {
			const theme = JSON.parse(readFileSync(file, "utf8")) as Theme;
			const palette = theme.applications?.blueprint;
			if (!palette) continue;
			const vars = (mode: "light" | "dark") =>
				Object.entries(palette[mode])
					.map(([key, value]) => `--${key}:${value};`)
					.join("") + diffVars(theme, mode);
			return `:root{${vars("light")}color-scheme:light}
:root[data-theme="dark"]{${vars("dark")}color-scheme:dark}
@media(prefers-color-scheme:dark){:root:not([data-theme="light"]){${vars("dark")}color-scheme:dark}}`;
		} catch {
			/* Try the next copy of the theme. */
		}
	}
	return "";
}
// GitHub's styles colour code by the system's light or dark setting. These
// rules colour it by the page's theme, which can differ from the system's.
function codeColorsCSS(): string {
	const css = readFileSync(
		join(
			import.meta.dir,
			"node_modules/github-markdown-css/github-markdown.css",
		),
		"utf8",
	);
	const colors = (mode: "light" | "dark") => {
		const start = css.indexOf(`@media (prefers-color-scheme: ${mode})`);
		const block = css.slice(start, css.indexOf("\n}", start));
		return (block.match(/--color-prettylights-[\w-]+:[^;]+;/g) ?? []).join("");
	};
	return ["light", "dark"]
		.map(
			(mode) =>
				`:root[data-theme="${mode}"] .markdown-body{${colors(mode as "light" | "dark")}}`,
		)
		.join("\n");
}
const theme = `${themeCSS()}\n${codeColorsCSS()}`;

const server = Bun.serve({
	port: Number(Bun.env.PORT) || 4380,
	development: Bun.env.MISSION_CONTROL_DEV === "1",
	routes: {
		"/": index,
		"/pr/*": index,
		"/theme.css": () =>
			new Response(theme, { headers: { "content-type": "text/css" } }),
		"/api/events": (req, bun) => events(req, bun),
		"/api/open": { POST: (req) => openInPages(req) },
		"/api/open-url": { POST: (req) => openUrl(req) },
		"/api/prs": async (req) => {
			const params = new URL(req.url).searchParams;
			const kind = params.get("state") === "merged" ? "merged" : "open";
			const days = daysParam(params.get("days"));
			return Response.json(await snapshot(params.has("fresh"), kind, days));
		},
		// POST only: other methods, a CORS preflight among them, get no route.
		"/api/pr/:repo/:number/review": {
			POST: async (req) => {
				try {
					return await postPRReview(req, req.params.repo, req.params.number);
				} catch (error) {
					console.error(`mission-control: ${(error as Error).message}`);
					return Response.json(
						{ error: (error as Error).message },
						{ status: 502 },
					);
				}
			},
		},
		"/api/pr/:repo/:number/comment": {
			POST: async (req) => {
				try {
					return await postPRComment(req, req.params.repo, req.params.number);
				} catch (error) {
					console.error(`mission-control: ${(error as Error).message}`);
					return Response.json(
						{ error: (error as Error).message },
						{ status: 502 },
					);
				}
			},
		},
		"/api/pr/:repo/:number/discussion": async (req) => {
			try {
				return await prDiscussion(req.params.repo, req.params.number);
			} catch (error) {
				console.error(`mission-control: ${(error as Error).message}`);
				return Response.json(
					{ error: (error as Error).message },
					{ status: 502 },
				);
			}
		},
		// Apart from the pull request itself, so the line diff never waits for
		// it.
		"/api/pr/:repo/:number/api": async (req) => {
			try {
				const asked = new URL(req.url).searchParams;
				return await prApi(req.params.repo, req.params.number, {
					comments: asked.has("comments"),
					private: asked.has("private"),
				});
			} catch (error) {
				console.error(`mission-control: ${(error as Error).message}`);
				return Response.json(
					{ error: (error as Error).message },
					{ status: 502 },
				);
			}
		},
		// The slowest answer of a pull request: the first one in a repository
		// fetches every source file.
		"/api/pr/:repo/:number/sites": async (req) => {
			try {
				return await prSites(req.params.repo, req.params.number);
			} catch (error) {
				console.error(`mission-control: ${(error as Error).message}`);
				return Response.json(
					{ error: (error as Error).message },
					{ status: 502 },
				);
			}
		},
		"/api/pr/:repo/:number/markdown": async (req) => {
			try {
				const path = new URL(req.url).searchParams.get("path") ?? "";
				return await prMarkdown(req.params.repo, req.params.number, path);
			} catch (error) {
				console.error(`mission-control: ${(error as Error).message}`);
				return Response.json(
					{ error: (error as Error).message },
					{ status: 502 },
				);
			}
		},
		"/api/pr/:repo/:number": async (req) => {
			try {
				return await prDetail(req.params.repo, req.params.number);
			} catch (error) {
				console.error(`mission-control: ${(error as Error).message}`);
				return Response.json(
					{ error: (error as Error).message },
					{ status: 502 },
				);
			}
		},
	},
});

console.log(`mission-control: ${org}/${team} on ${server.url}`);

// Build the Go helper now, so the first API view finds it ready. Without Go,
// the view reports that when it is asked for.
buildGoHelper().catch(() => {});

// Fetch the default view, open pull requests of the last 7 days, now, so
// the first visit finds it ready.
void snapshot(false, "open", 7);

// A pull request's discussion: the threads of review comments, as rows
// under their lines in the diff, and the conversation, under the
// description. One switch turns all of it on. While it is off, the page
// asks GitHub for none of it.
import { useEffect, useMemo, useRef, useState } from "preact/hooks";
import {
	type CommentAnchor,
	type CommentRequest,
	type DiffSide,
	type Discussion,
	type PatchRow,
	type PRFile,
	patchRows,
	rowOf,
	type Thread,
	type ThreadComment,
	type TimelineEntry,
} from "./model.ts";
import {
	ago,
	count,
	el,
	openLinksInNewTabs,
	save,
	saved,
	takesText,
} from "./ui.tsx";

// A comment being written on a file or on lines of its diff.
export type Draft = {
	path: string;
	// The row it sits under: a line of a side, or line 0 for the file.
	side: DiffSide;
	line: number;
	anchor: CommentAnchor;
	// The head commit whose diff the lines were picked in.
	commitId: string;
	text: string;
	posting: boolean;
	error: string | null;
	// The lines picked were in two hunks, so the comment is on one line.
	cut: boolean;
	// The box takes the cursor the next time it is drawn.
	focus: boolean;
	// Counts each time the box is asked for, so its row is drawn again.
	opened: number;
};

type Reply = {
	text: string;
	posting: boolean;
	error: string | null;
	focus: boolean;
};

// What the reviewer has open. It outlives a redraw of a row and a switch of
// the view, so text being written stays.
export type TalkUi = {
	// By the row a draft sits under.
	drafts: Map<string, Draft>;
	// The open reply boxes, by thread.
	replies: Map<string, Reply>;
	// The threads the reviewer folded or unfolded, by thread.
	folds: Map<string, boolean>;
};

export const rowKey = (path: string, side: DiffSide, line: number) =>
	`${path}\n${side}:${line}`;

export type TalkActions = {
	viewer: string;
	fold: (thread: Thread, folded: boolean) => void;
	reply: (thread: Thread) => void;
	dropReply: (thread: Thread) => void;
	sendReply: (thread: Thread) => void;
	dropDraft: (draft: Draft) => void;
	// Whether the comment was posted.
	sendDraft: (draft: Draft) => Promise<boolean>;
	// Marks a thread's lines in the diff, where the diff shows them.
	showLines?: (thread: Thread) => void;
};

// A row outlives the render that drew it, so its buttons look the actions
// up when pressed: the pull request may have loaded again since.
export function liveActions(now: { current: TalkActions | null }): TalkActions {
	return {
		get viewer() {
			return now.current?.viewer ?? "";
		},
		fold: (thread, folded) => now.current?.fold(thread, folded),
		reply: (thread) => now.current?.reply(thread),
		dropReply: (thread) => now.current?.dropReply(thread),
		sendReply: (thread) => now.current?.sendReply(thread),
		dropDraft: (draft) => now.current?.dropDraft(draft),
		sendDraft: async (draft) => (await now.current?.sendDraft(draft)) ?? false,
		showLines: (thread) => now.current?.showLines?.(thread),
	};
}

export type Talk = {
	on: boolean;
	toggle: () => void;
	// The head commit of the pull request as the page shows it.
	headSha: string;
	data: Discussion | null;
	loading: boolean;
	error: string | null;
	ui: TalkUi;
	// Counts up when a row has to be drawn again.
	tick: number;
	redraw: () => void;
	// Loads the discussion again, and the pull request when it has new
	// commits, also after that failed before.
	reload: () => void;
	actions: TalkActions;
};

type Loaded = {
	headSha: string;
	csrfToken: string;
	viewer: string;
};

// The discussion of one pull request. `pr` is the pull request as it last
// loaded: the discussion loads again whenever it does, as after a review or
// when the page shows again. `reloadPr` loads the pull request again.
export function useTalk(
	repo: string,
	number: number,
	pr: Loaded | null,
	active: boolean,
	reloadPr: () => Promise<unknown>,
): Talk {
	// The reviewer's choice holds for every pull request.
	const [on, setOn] = useState(() => saved("mc-discussion") === "1");
	const [state, setState] = useState<{
		data: Discussion | null;
		loading: boolean;
		error: string | null;
	}>({ data: null, loading: false, error: null });
	const [tick, setTick] = useState(0);
	const ui = useRef<TalkUi>({
		drafts: new Map(),
		replies: new Map(),
		folds: new Map(),
	}).current;
	const redraw = () => setTick((n) => n + 1);
	// Only the newest answer counts.
	const asked = useRef(0);
	// The head commit the page was last found behind.
	const behind = useRef("");
	const load = async () => {
		const mine = ++asked.current;
		setState((old) => ({ ...old, loading: true, error: null }));
		try {
			const res = await fetch(`/api/pr/${repo}/${number}/discussion`);
			const json = (await res.json()) as Discussion & { error?: string };
			if (!res.ok) throw new Error(json.error ?? `HTTP ${res.status}`);
			if (mine !== asked.current) return;
			// The threads' lines are the newest commit's. A page that shows an
			// older one loads the pull request again, once for each new commit,
			// and that loads the discussion again.
			// A page that is in step may fall behind again.
			if (json.headSha === pr?.headSha) behind.current = "";
			const stale =
				!!pr && json.headSha !== pr.headSha && behind.current !== json.headSha;
			setState({ data: json, loading: stale, error: null });
			if (!stale) return;
			behind.current = json.headSha;
			await reloadPr();
			if (mine === asked.current)
				setState((old) => ({ ...old, loading: false }));
		} catch (error) {
			if (mine === asked.current)
				setState((old) => ({
					...old,
					loading: false,
					error: (error as Error).message,
				}));
		}
	};
	// A page opened in the background waits until it shows: the review page
	// loads the pull request again then, which runs this.
	const activeNow = useRef(active);
	activeNow.current = active;
	useEffect(() => {
		if (on && pr && activeNow.current) load();
	}, [on, pr]);
	// A page that was in the background takes the choice made since.
	useEffect(() => {
		if (active) setOn(saved("mc-discussion") === "1");
	}, [active]);

	const post = async (comment: CommentRequest) => {
		const res = await fetch(`/api/pr/${repo}/${number}/comment`, {
			method: "POST",
			headers: {
				"content-type": "application/json",
				"x-mission-control-token": pr?.csrfToken ?? "",
			},
			body: JSON.stringify(comment),
		});
		const json = (await res.json().catch(() => ({}))) as { error?: string };
		if (!res.ok) throw new Error(json.error ?? `HTTP ${res.status}`);
	};
	// Posts what a box holds, then loads the threads, so the comment shows
	// where the box was. `posted` puts the box away before the row is drawn
	// again. A refusal stays in the box with the text. An empty box, or one
	// that is posting, sends nothing.
	const send = async (
		box: {
			text: string;
			posting: boolean;
			error: string | null;
			focus: boolean;
		},
		comment: CommentRequest,
		posted: () => void,
	): Promise<"posted" | "refused" | "nothing"> => {
		if (box.posting || !box.text.trim()) return "nothing";
		box.posting = true;
		box.error = null;
		redraw();
		try {
			await post(comment);
			await load();
			posted();
			return "posted";
		} catch (error) {
			box.error = (error as Error).message;
			// The box was drawn again while it posted, without the cursor. It
			// takes the cursor back, unless the reviewer writes elsewhere by now.
			if (!typingElsewhere(box)) box.focus = true;
			return "refused";
		} finally {
			box.posting = false;
			redraw();
		}
	};

	// Loads the discussion, and the pull request when it has new commits,
	// also when that was tried before.
	const reload = () => {
		behind.current = "";
		void load();
	};

	const actions: TalkActions = {
		viewer: pr?.viewer ?? "",
		fold: (thread, folded) => {
			ui.folds.set(thread.id, folded);
			redraw();
		},
		reply: (thread) => {
			const open = ui.replies.get(thread.id);
			if (open) open.focus = true;
			else
				ui.replies.set(thread.id, {
					text: "",
					posting: false,
					error: null,
					focus: true,
				});
			redraw();
		},
		dropReply: (thread) => {
			ui.replies.delete(thread.id);
			redraw();
		},
		sendReply: async (thread) => {
			const reply = ui.replies.get(thread.id);
			if (!reply || thread.replyTo === null) return;
			await send(
				reply,
				{ kind: "reply", body: reply.text, inReplyTo: thread.replyTo },
				() => ui.replies.delete(thread.id),
			);
		},
		dropDraft: (draft) => {
			ui.drafts.delete(rowKey(draft.path, draft.side, draft.line));
			redraw();
		},
		sendDraft: async (draft) => {
			const result = await send(
				draft,
				{
					kind: "thread",
					body: draft.text,
					commitId: draft.commitId,
					path: draft.path,
					anchor: draft.anchor,
				},
				() => ui.drafts.delete(rowKey(draft.path, draft.side, draft.line)),
			);
			// A refusal may mean new commits: the load brings the page up to
			// them, and the lines can be picked again in the new diff.
			if (result === "refused") reload();
			return result === "posted";
		},
	};

	return {
		on,
		toggle: () => {
			save("mc-discussion", on ? "0" : "1");
			setOn(!on);
		},
		headSha: pr?.headSha ?? "",
		...state,
		ui,
		tick,
		redraw,
		reload,
		actions,
	};
}

// The threads the diff shows, by file, and the others: on lines that are no
// longer in the diff, or in a file whose diff does not show.
export function placeThreads(files: PRFile[], threads: Thread[]) {
	const byPath = new Map<string, Thread[]>();
	const loose: Thread[] = [];
	const filesByPath = new Map(files.map((file) => [file.path, file]));
	const rows = new Map<string, PatchRow[]>();
	for (const thread of threads) {
		const file = filesByPath.get(thread.path);
		let shown = !!file?.patch && file.status !== "removed";
		if (shown && thread.subject === "line") {
			let known = rows.get(thread.path);
			if (!known) {
				known = patchRows(file?.patch ?? "");
				rows.set(thread.path, known);
			}
			shown =
				thread.line !== null &&
				rowOf(known, { side: thread.side, line: thread.line }) >= 0;
		}
		if (shown)
			byPath.set(thread.path, [...(byPath.get(thread.path) ?? []), thread]);
		else loose.push(thread);
	}
	return { byPath, loose };
}

// The comments being written whose row the diff no longer has: a file that
// is gone from it, or lines that new commits moved out of it. The diff
// cannot show their boxes, so the conversation does.
export function lostDrafts(files: PRFile[], drafts: Iterable<Draft>): Draft[] {
	const filesByPath = new Map(files.map((file) => [file.path, file]));
	return [...drafts].filter((draft) => {
		const file = filesByPath.get(draft.path);
		if (!file?.patch || file.status === "removed") return true;
		return (
			draft.line !== 0 &&
			rowOf(patchRows(file.patch), { side: draft.side, line: draft.line }) < 0
		);
	});
}

// The row a thread sits under: its last line, or line 0 for a file's own.
export const threadRow = (thread: Thread) =>
	thread.subject === "file" || thread.line === null
		? { side: "RIGHT" as DiffSide, line: 0 }
		: { side: thread.side, line: thread.line };

// A short number for a text, to tell when a comment was edited.
function hash(text: string) {
	let sum = 5381;
	for (let i = 0; i < text.length; i++)
		sum = (Math.imul(sum, 33) ^ text.charCodeAt(i)) >>> 0;
	return sum;
}

// What a redraw of a row depends on, so a row with nothing new stays as it
// is, with the cursor in its box.
export function talkLook(threads: Thread[], draft: Draft | null, ui: TalkUi) {
	const parts = threads.map((thread) => {
		const reply = ui.replies.get(thread.id);
		return [
			thread.id,
			thread.resolved,
			thread.outdated,
			thread.startLine,
			thread.line,
			ui.folds.get(thread.id),
			thread.comments
				.map((c) => `${c.id}${c.pending}${hash(c.bodyHTML)}`)
				.join(),
			reply ? `${reply.posting}${reply.error}` : "",
		].join(":");
	});
	if (draft)
		parts.push(
			`draft:${draft.opened}:${draft.posting}:${draft.error}:${draft.cut}`,
		);
	return parts.join("|");
}

function linesText(
	line: number | null,
	startLine: number | null | undefined,
): string {
	if (line === null) return "";
	return startLine && startLine !== line
		? `Lines ${startLine}–${line}`
		: `Line ${line}`;
}

const textOf = (html: string) =>
	new DOMParser().parseFromString(html, "text/html").body.textContent ?? "";

// The cursor goes into a box once the viewer has put its row on the page,
// which can take a few frames.
function focusSoon(input: HTMLTextAreaElement, tries = 20) {
	requestAnimationFrame(() => {
		input.focus();
		if (document.activeElement === input)
			input.setSelectionRange(input.value.length, input.value.length);
		else if (tries > 0) focusSoon(input, tries - 1);
	});
}

// The textarea each box was last drawn with, and the box the cursor was
// last in, until the reviewer took it out: with Escape or Tab, or with a
// press elsewhere. A blur does not tell, since the viewer blurs a row it
// draws again.
const inputs = new WeakMap<object, HTMLTextAreaElement>();
let lastFocused: object | null = null;
let watchingPresses = false;

// Whether the cursor is in a field other than a box's own, which keeps it.
function typingElsewhere(box: object) {
	let at = document.activeElement;
	// The field in focus can be inside a shadow root, as in the file tree.
	while (at?.shadowRoot?.activeElement) at = at.shadowRoot.activeElement;
	return at !== inputs.get(box) && takesText(at);
}

function watchPresses() {
	if (watchingPresses) return;
	watchingPresses = true;
	document.addEventListener(
		"pointerdown",
		(event) => {
			if (lastFocused && event.composedPath()[0] !== inputs.get(lastFocused))
				lastFocused = null;
		},
		true,
	);
}

// A box to write a comment in. Command or Control with Enter posts it.
// Escape closes an empty box, and leaves one with text in it.
function composer(
	box: { text: string; posting: boolean; error: string | null; focus: boolean },
	text: { placeholder: string; send: string; as: string },
	on: { send: () => void; drop: () => void },
): HTMLElement {
	const form = el("div", "talk-compose", "");
	const input = el("textarea", "", "") as HTMLTextAreaElement;
	input.rows = 3;
	input.placeholder = text.placeholder;
	input.value = box.text;
	input.disabled = box.posting;
	const send = el(
		"button",
		"talk-send",
		box.posting ? `${text.send}…` : text.send,
	) as HTMLButtonElement;
	send.type = "button";
	send.disabled = box.posting || !box.text.trim();
	send.title = `Post as ${text.as} (⌘Enter)`;
	send.onclick = on.send;
	const drop = el("button", "", "Cancel") as HTMLButtonElement;
	drop.type = "button";
	drop.disabled = box.posting;
	drop.onclick = on.drop;
	input.oninput = () => {
		box.text = input.value;
		send.disabled = !input.value.trim();
	};
	input.onkeydown = (event) => {
		if (event.key === "Enter" && (event.metaKey || event.ctrlKey)) {
			event.preventDefault();
			on.send();
		} else if (event.key === "Escape") {
			event.preventDefault();
			event.stopPropagation();
			lastFocused = null;
			if (input.value.trim()) input.blur();
			else on.drop();
		} else if (event.key === "Tab") lastFocused = null;
	};
	const row = el("div", "row", "");
	if (box.error) row.append(el("span", "refused", box.error));
	row.append(drop, send);
	form.append(input, row);
	watchPresses();
	input.onfocus = () => {
		lastFocused = box;
	};
	// A box drawn again keeps the cursor it had, also when its old textarea
	// is gone from the page already: keys typed outside a box are the
	// review's shortcuts.
	const had = lastFocused === box && !typingElsewhere(box);
	inputs.set(box, input);
	// A box that is posting takes no cursor. It asks for it if refused.
	if ((box.focus || had) && !box.posting) {
		box.focus = false;
		focusSoon(input);
	}
	return form;
}

function commentBox(comment: ThreadComment): HTMLElement {
	const box = el("article", "talk-comment", "");
	const head = el("header", "", "");
	// A deleted account has no picture.
	if (comment.author.avatarUrl) {
		const avatar = el("img", "talk-avatar", "") as HTMLImageElement;
		avatar.src = comment.author.avatarUrl;
		avatar.alt = "";
		avatar.loading = "lazy";
		head.append(avatar);
	}
	const link = el("a", "talk-link", "↗") as HTMLAnchorElement;
	link.href = comment.url;
	link.target = "_blank";
	link.rel = "noopener";
	link.title = "Open on GitHub";
	head.append(
		el("b", "", comment.author.login),
		el("span", "muted", ago(comment.createdAt, Date.now())),
	);
	if (comment.pending) {
		const tag = el("span", "gen", "pending");
		tag.title =
			"Part of a review you started on GitHub. Only you see it until you submit that review.";
		head.append(tag);
	}
	head.append(link);
	const body = el("div", "markdown-body talk-body", "");
	// GitHub sanitized this HTML when it rendered the comment.
	body.innerHTML = comment.bodyHTML;
	openLinksInNewTabs(body);
	box.append(head, body);
	return box;
}

// One thread: a line that says where it is and folds it, its comments, and
// a reply. `loose` is a thread the diff does not show, listed under the
// conversation with its file.
export function threadBox(
	thread: Thread,
	ui: TalkUi,
	actions: TalkActions,
	loose = false,
): HTMLElement {
	const folded = ui.folds.get(thread.id) ?? (thread.resolved || loose);
	const box = el(
		"section",
		["thread", thread.resolved && "resolved", folded && "folded"]
			.filter(Boolean)
			.join(" "),
		"",
	);
	const head = el("div", "thread-head", "");
	const fold = el("button", "thread-fold", "") as HTMLButtonElement;
	fold.type = "button";
	fold.title = folded ? "Show the thread" : "Fold the thread";
	fold.onclick = () => actions.fold(thread, !folded);
	fold.append(el("span", "sites-fold", folded ? "▸" : "▾"));
	const lines =
		thread.subject === "file"
			? "File"
			: thread.line === null
				? linesText(thread.originalLine, thread.originalStartLine)
				: linesText(thread.line, thread.startLine);
	if (loose) fold.append(el("span", "thread-path", thread.path));
	const where = el("button", "thread-where", lines) as HTMLButtonElement;
	where.type = "button";
	if (actions.showLines && !loose && thread.subject === "line") {
		where.title = "Mark these lines in the diff";
		where.onclick = () => actions.showLines?.(thread);
	} else where.disabled = true;
	head.append(fold, where);
	if (thread.resolved) head.append(el("span", "gen resolved", "resolved"));
	if (thread.outdated) {
		const tag = el("span", "gen", "outdated");
		tag.title = "The pull request changed these lines after the comment";
		head.append(tag);
	}
	const first = thread.comments[0];
	if (folded && first) {
		const others = thread.comments.length - 1;
		head.append(
			el("b", "thread-by", first.author.login),
			el("span", "thread-gist muted", textOf(first.bodyHTML).trim()),
		);
		if (others > 0)
			head.append(
				el(
					"span",
					"muted thread-more",
					`+${count(others, "reply", "replies")}`,
				),
			);
	}
	box.append(head);
	if (folded) return box;

	for (const comment of thread.comments) box.append(commentBox(comment));
	const reply = ui.replies.get(thread.id);
	if (reply)
		box.append(
			composer(
				reply,
				{ placeholder: "Reply", send: "Reply", as: actions.viewer },
				{
					send: () => actions.sendReply(thread),
					drop: () => actions.dropReply(thread),
				},
			),
		);
	else if (thread.replyTo !== null) {
		const open = el("button", "link talk-reply", "Reply") as HTMLButtonElement;
		open.type = "button";
		open.onclick = () => actions.reply(thread);
		box.append(open);
	}
	return box;
}

// `loose` is a box the diff has no row for, listed under the conversation
// with its file.
function draftBox(
	draft: Draft,
	actions: TalkActions,
	loose = false,
): HTMLElement {
	const box = el("section", "thread draft", "");
	const { anchor } = draft;
	const head = el("div", "thread-head", "");
	if (loose) head.append(el("span", "thread-path", draft.path));
	head.append(
		el(
			"span",
			"thread-where",
			anchor.subject === "file"
				? "Comment on the file"
				: `Comment on ${linesText(anchor.line, anchor.startLine).toLowerCase()}`,
		),
	);
	if (draft.cut)
		head.append(
			el(
				"span",
				"muted",
				"GitHub takes lines of one hunk, so this is on the line you ended on.",
			),
		);
	box.append(
		head,
		composer(
			draft,
			{ placeholder: "Write a comment", send: "Comment", as: actions.viewer },
			{
				send: () => actions.sendDraft(draft),
				drop: () => actions.dropDraft(draft),
			},
		),
	);
	return box;
}

// What a row of the diff holds: the threads that end on a line, and the
// comment being written there.
export type TalkNote = { threads: Thread[]; draft: Draft | null };

export function talkRow(
	note: TalkNote,
	ui: TalkUi,
	actions: TalkActions,
): HTMLElement {
	const row = el("div", "talk", "");
	for (const thread of note.threads) row.append(threadBox(thread, ui, actions));
	if (note.draft) row.append(draftBox(note.draft, actions));
	return row;
}

const VERDICT_TEXT: Record<string, [string, string]> = {
	APPROVED: ["approved", "r-approved"],
	CHANGES_REQUESTED: ["requested changes", "r-changes"],
	COMMENTED: ["reviewed", ""],
	DISMISSED: ["reviewed, since dismissed", "muted"],
};

function Entry({ entry }: { entry: TimelineEntry }) {
	const body = useRef<HTMLDivElement>(null);
	useEffect(() => {
		if (body.current) openLinksInNewTabs(body.current);
	}, [entry.bodyHTML]);
	const [verb, cls] = entry.state
		? VERDICT_TEXT[entry.state]
		: ["commented", ""];
	const line = (
		<>
			{entry.author.avatarUrl && (
				<img
					class="talk-avatar"
					src={entry.author.avatarUrl}
					alt=""
					loading="lazy"
				/>
			)}
			<b>{entry.author.login}</b>
			<span class={cls}>{verb}</span>
			<span class="muted">{ago(entry.at, Date.now())}</span>
			{entry.lineComments > 0 && (
				<span class="muted">
					{count(entry.lineComments, "comment")} on the diff
				</span>
			)}
			<a
				class="talk-link"
				href={entry.url}
				target="_blank"
				rel="noopener"
				title="Open on GitHub"
			>
				↗
			</a>
		</>
	);
	// An approval without a summary is its line only.
	if (!entry.bodyHTML.trim()) return <div class="talk-entry bare">{line}</div>;
	return (
		<details class="talk-entry" open={!entry.folded}>
			<summary>{line}</summary>
			<div
				class="markdown-body talk-body"
				ref={body}
				// GitHub sanitized this HTML when it rendered the comment.
				dangerouslySetInnerHTML={{ __html: entry.bodyHTML }}
			/>
		</details>
	);
}

// A thread or a comment box the diff does not show, drawn as in the diff.
// It is drawn again only when its look changed: every load brings new
// thread objects, and a new draw takes the cursor out of an open box.
function Loose({
	talk,
	look,
	draw,
}: {
	talk: Talk;
	look: string;
	draw: (actions: TalkActions) => HTMLElement;
}) {
	const host = useRef<HTMLDivElement>(null);
	const now = useRef<TalkActions | null>(talk.actions);
	now.current = talk.actions;
	const actions = useMemo(() => liveActions(now), []);
	useEffect(() => {
		host.current?.replaceChildren(draw(actions));
	}, [look]);
	return <div class="talk" ref={host} />;
}

// The pull request's own conversation, under the description: its comments
// and its reviews with their summaries, oldest first, then the threads the
// diff does not show. `drafts` are the comments being written that it does
// not show either.
export function Conversation({
	talk,
	loose,
	drafts,
}: {
	talk: Talk;
	loose: Thread[];
	drafts: Draft[];
}) {
	const { data } = talk;
	// The threads wait until the page shows the commit their lines are on.
	const behind = !!data && !!talk.headSha && data.headSha !== talk.headSha;
	return (
		<section class="conversation">
			<div class="conversation-column">
				<h2>
					Conversation
					{talk.loading && <i class="spinner" />}
				</h2>
				{talk.error && (
					<p class="error">Could not load the discussion: {talk.error}</p>
				)}
				{behind && !talk.loading && (
					<p class="error">
						The pull request has new commits that this page could not load, so
						the comments on the diff wait.{" "}
						<button type="button" class="link" onClick={talk.reload}>
							Load them
						</button>
					</p>
				)}
				{data && data.timeline.length === 0 && loose.length === 0 && (
					<p class="muted">No comments or reviews.</p>
				)}
				{data?.timeline.map((entry) => (
					<Entry key={entry.id} entry={entry} />
				))}
				{loose.length > 0 && (
					<>
						<h3 title="On lines the pull request changed since, or in a file whose diff does not show">
							{count(loose.length, "thread")} outside the diff
						</h3>
						{loose.map((thread) => (
							<Loose
								key={thread.id}
								talk={talk}
								look={talkLook([thread], null, talk.ui)}
								draw={(actions) => threadBox(thread, talk.ui, actions, true)}
							/>
						))}
					</>
				)}
				{drafts.length > 0 && (
					<>
						<h3>
							{count(drafts.length, "comment")} not posted, on lines the diff no
							longer has
						</h3>
						<p class="muted">
							Copy the text, pick the lines again in the diff and paste it
							there.
						</p>
						{drafts.map((draft) => (
							<Loose
								key={rowKey(draft.path, draft.side, draft.line)}
								talk={talk}
								look={talkLook([], draft, talk.ui)}
								draw={(actions) => draftBox(draft, actions, true)}
							/>
						))}
					</>
				)}
			</div>
		</section>
	);
}

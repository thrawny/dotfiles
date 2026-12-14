// Reads the team's members and their open pull requests from GitHub.
import { graphql } from "@octokit/graphql";
import type {
	CommentRequest,
	RawPR,
	RawThread,
	RawTimeline,
	ReviewEvent,
} from "./model.ts";

const REST = "https://api.github.com";
// GitHub lists at most 3000 files of a pull request, 100 to a page.
const FILE_PAGES = 30;

// Pages of 100 with check and comment fields time out at GitHub (HTTP 502),
// so each author's search pages through 30 at a time.
const PAGE = 30;

const PR_FIELDS = `
  number title url isDraft createdAt updatedAt mergedAt headRefName headRefOid
  additions deletions changedFiles
  reviewDecision
  author { login }
  repository { name }
  labels(first: 20) { nodes { name color } }
  commits(last: 1) { nodes { commit { statusCheckRollup { state } } } }
  latestReviews(first: 20) { nodes { author { login } state submittedAt } }
  comments(last: 30) { nodes { body } }
  reviews(last: 20) { nodes { body } }`;

const PR_QUERY = `
query($q: String!, $after: String) {
  search(type: ISSUE, query: $q, first: ${PAGE}, after: $after) {
    pageInfo { hasNextPage endCursor }
    nodes { ... on PullRequest { ${PR_FIELDS} } }
  }
}`;

const ONE_PR_QUERY = `
query($org: String!, $repo: String!, $number: Int!) {
  repository(owner: $org, name: $repo) {
    pullRequest(number: $number) { ${PR_FIELDS} bodyHTML baseRefOid }
  }
}`;

const MEMBERS_QUERY = `
query($org: String!, $team: String!) {
  organization(login: $org) { team(slug: $team) {
    members(first: 100) { nodes { login } }
  } }
}`;

type SearchResult = {
	search: {
		pageInfo: { hasNextPage: boolean; endCursor: string | null };
		nodes: RawPR[];
	};
};

export function client(token: string) {
	return graphql.defaults({ headers: { authorization: `token ${token}` } });
}

export type Client = ReturnType<typeof client>;

export async function teamMembers(
	gh: Client,
	org: string,
	team: string,
): Promise<string[]> {
	const result = await gh<{
		organization: { team: { members: { nodes: { login: string }[] } } | null };
	}>(MEMBERS_QUERY, { org, team });
	const found = result.organization.team;
	if (!found) throw new Error(`GitHub team ${org}/${team} not found`);
	return found.members.nodes.map((m) => m.login).sort(caseless);
}

// The author's open pull requests, only those opened on or after the day
// `since` when it is given.
export function openPRs(
	gh: Client,
	org: string,
	author: string,
	since: string | null,
): Promise<RawPR[]> {
	const opened = since ? ` created:>=${since}` : "";
	return searchPRs(
		gh,
		`is:pr is:open archived:false org:${org} author:${author}${opened}`,
	);
}

// The author's pull requests merged on or after the day `since`, such as
// `2026-11-11`.
export function mergedPRs(
	gh: Client,
	org: string,
	author: string,
	since: string,
): Promise<RawPR[]> {
	return searchPRs(
		gh,
		`is:pr is:merged archived:false org:${org} author:${author} merged:>=${since}`,
	);
}

async function searchPRs(gh: Client, q: string): Promise<RawPR[]> {
	const prs: RawPR[] = [];
	let after: string | null = null;
	do {
		const result: SearchResult = await gh<SearchResult>(PR_QUERY, {
			q,
			after,
		});
		prs.push(...result.search.nodes);
		after = result.search.pageInfo.hasNextPage
			? result.search.pageInfo.endCursor
			: null;
	} while (after);
	return prs;
}

// baseRefOid is the tip of the base branch, which can be ahead of the commit
// the pull request branched from.
export type OnePR = RawPR & { bodyHTML: string; baseRefOid: string };

export async function pullRequest(
	gh: Client,
	org: string,
	repo: string,
	number: number,
): Promise<OnePR | null> {
	const result = await gh<{
		repository: { pullRequest: OnePR | null } | null;
	}>(ONE_PR_QUERY, { org, repo, number });
	return result.repository?.pullRequest ?? null;
}

export type RestFile = {
	filename: string;
	previous_filename?: string;
	status: string;
	additions: number;
	deletions: number;
	patch?: string;
};

async function rest(token: string, path: string, accept: string) {
	return fetch(`${REST}${path}`, {
		headers: {
			authorization: `token ${token}`,
			accept,
			"x-github-api-version": "2022-11-28",
		},
	});
}

export async function prFiles(
	token: string,
	org: string,
	repo: string,
	number: number,
): Promise<RestFile[]> {
	const files: RestFile[] = [];
	for (let page = 1; page <= FILE_PAGES; page++) {
		const res = await rest(
			token,
			`/repos/${org}/${repo}/pulls/${number}/files?per_page=100&page=${page}`,
			"application/vnd.github+json",
		);
		if (!res.ok) throw new Error(`GitHub files: HTTP ${res.status}`);
		const batch = (await res.json()) as RestFile[];
		files.push(...batch);
		if (batch.length < 100) break;
	}
	return files;
}

// The repository's root .gitattributes at a commit, or "" without one.
export async function gitattributes(
	token: string,
	org: string,
	repo: string,
	sha: string,
): Promise<string> {
	const res = await rest(
		token,
		`/repos/${org}/${repo}/contents/.gitattributes?ref=${sha}`,
		"application/vnd.github.raw+json",
	);
	if (res.status === 404) return "";
	if (!res.ok) throw new Error(`GitHub .gitattributes: HTTP ${res.status}`);
	return res.text();
}

// A file's text at a commit.
export async function fileAt(
	token: string,
	org: string,
	repo: string,
	path: string,
	sha: string,
): Promise<string> {
	const res = await rest(
		token,
		`/repos/${org}/${repo}/contents/${path.split("/").map(encodeURIComponent).join("/")}?ref=${sha}`,
		"application/vnd.github.raw+json",
	);
	if (!res.ok) throw new Error(`GitHub ${path}: HTTP ${res.status}`);
	return res.text();
}

// The commit a pull request's diff starts from: the newest commit its base
// and head share.
export async function mergeBase(
	token: string,
	org: string,
	repo: string,
	base: string,
	head: string,
): Promise<string> {
	const res = await rest(
		token,
		`/repos/${org}/${repo}/compare/${base}...${head}?per_page=1`,
		"application/vnd.github+json",
	);
	if (!res.ok) throw new Error(`GitHub compare: HTTP ${res.status}`);
	const json = (await res.json()) as { merge_base_commit?: { sha?: string } };
	const sha = json.merge_base_commit?.sha;
	if (!sha) throw new Error("GitHub compare: no merge base");
	return sha;
}

// Markdown as GitHub renders and sanitizes it. The repository is the
// context for links such as #12.
export async function renderMarkdown(
	token: string,
	org: string,
	repo: string,
	text: string,
): Promise<string> {
	const res = await fetch(`${REST}/markdown`, {
		method: "POST",
		headers: {
			authorization: `token ${token}`,
			accept: "application/vnd.github+json",
			"content-type": "application/json",
			"x-github-api-version": "2022-11-28",
		},
		body: JSON.stringify({ text, mode: "gfm", context: `${org}/${repo}` }),
	});
	if (!res.ok) throw new Error(`GitHub markdown: HTTP ${res.status}`);
	return res.text();
}

export async function viewerLogin(gh: Client): Promise<string> {
	const result = await gh<{ viewer: { login: string } }>(
		"query { viewer { login } }",
	);
	return result.viewer.login;
}

// What GitHub answered to a write: its status, and its reason when it
// refused.
type Written = { status: number; state: string | null; message: string | null };

async function write(
	token: string,
	path: string,
	body: unknown,
): Promise<Written> {
	const res = await fetch(`${REST}${path}`, {
		method: "POST",
		headers: {
			authorization: `token ${token}`,
			accept: "application/vnd.github+json",
			"content-type": "application/json",
			"x-github-api-version": "2022-11-28",
		},
		body: JSON.stringify(body),
	});
	const json = (await res.json().catch(() => ({}))) as {
		state?: string;
		message?: string;
		errors?: (string | { message?: string })[];
	};
	// A refused write names what was wrong in its errors, such as a line
	// outside the diff.
	const details = (json.errors ?? [])
		.map((error) => (typeof error === "string" ? error : error.message))
		.filter(Boolean);
	return {
		status: res.status,
		state: json.state ?? null,
		message: [json.message, ...details].filter(Boolean).join(": ") || null,
	};
}

// Posts a review on the given commit. GitHub refuses it when the commit is
// not in the pull request.
export function postReview(
	token: string,
	org: string,
	repo: string,
	number: number,
	review: { event: ReviewEvent; body: string; commitId: string },
): Promise<Written> {
	return write(token, `/repos/${org}/${repo}/pulls/${number}/reviews`, {
		event: review.event,
		body: review.body,
		commit_id: review.commitId,
	});
}

// Posts one review comment at once, outside a review: a new thread on a file
// or on lines of its diff, or a reply to a thread. GitHub refuses lines the
// diff does not show.
export function postComment(
	token: string,
	org: string,
	repo: string,
	number: number,
	comment: CommentRequest,
): Promise<Written> {
	const comments = `/repos/${org}/${repo}/pulls/${number}/comments`;
	if (comment.kind === "reply")
		return write(token, `${comments}/${comment.inReplyTo}/replies`, {
			body: comment.body,
		});
	const { anchor } = comment;
	return write(token, comments, {
		body: comment.body,
		commit_id: comment.commitId,
		path: comment.path,
		...(anchor.subject === "file"
			? { subject_type: "file" }
			: {
					line: anchor.line,
					side: anchor.side,
					...(anchor.startLine !== undefined && {
						start_line: anchor.startLine,
						start_side: anchor.startSide,
					}),
				}),
	});
}

const AUTHOR = "author { __typename login avatarUrl(size: 48) }";

// The threads of review comments, 50 to a page.
const THREADS_QUERY = `
query($org: String!, $repo: String!, $number: Int!, $after: String) {
  repository(owner: $org, name: $repo) { pullRequest(number: $number) {
    reviewThreads(first: 50, after: $after) {
      pageInfo { hasNextPage endCursor }
      nodes {
        id isResolved isOutdated path subjectType
        line startLine originalLine originalStartLine diffSide startDiffSide
        comments(first: 50) {
          nodes { id databaseId state createdAt url bodyHTML ${AUTHOR} }
        }
      }
    }
  } }
}`;
// A pull request with more threads than these pages hold shows the first.
const THREAD_PAGES = 10;

// The newest comments and reviews of the conversation. GitHub renders and
// sanitizes the Markdown, as on its own page.
const TIMELINE_QUERY = `
query($org: String!, $repo: String!, $number: Int!) {
  repository(owner: $org, name: $repo) { pullRequest(number: $number) {
    comments(last: 50) {
      nodes { id createdAt url bodyHTML isMinimized ${AUTHOR} }
    }
    reviews(last: 50) {
      nodes {
        id state submittedAt createdAt url bodyHTML ${AUTHOR}
        comments { totalCount }
      }
    }
  } }
}`;

type ThreadsPage = {
	repository: {
		pullRequest: {
			reviewThreads: {
				pageInfo: { hasNextPage: boolean; endCursor: string | null };
				nodes: RawThread[];
			};
		} | null;
	} | null;
};

export async function reviewThreads(
	gh: Client,
	org: string,
	repo: string,
	number: number,
): Promise<RawThread[]> {
	const threads: RawThread[] = [];
	let after: string | null = null;
	for (let page = 0; page < THREAD_PAGES; page++) {
		const result: ThreadsPage = await gh<ThreadsPage>(THREADS_QUERY, {
			org,
			repo,
			number,
			after,
		});
		const found = result.repository?.pullRequest?.reviewThreads;
		if (!found) break;
		threads.push(...found.nodes);
		after = found.pageInfo.hasNextPage ? found.pageInfo.endCursor : null;
		if (!after) break;
	}
	return threads;
}

export async function timeline(
	gh: Client,
	org: string,
	repo: string,
	number: number,
): Promise<RawTimeline | null> {
	const result = await gh<{
		repository: { pullRequest: RawTimeline | null } | null;
	}>(TIMELINE_QUERY, { org, repo, number });
	return result.repository?.pullRequest ?? null;
}

export function caseless(a: string, b: string) {
	return a.localeCompare(b, undefined, { sensitivity: "base" });
}

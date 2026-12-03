// Finds the call sites of a pull request's modules: where the rest of the
// repository uses what they declare, at the head commit.
import { join } from "node:path";
import {
	type ApiModule,
	type ApiSites,
	type CallSite,
	dirname,
	type FoundSymbol,
	LANGUAGES,
	type LanguageId,
	type SitesRequest,
	type SymbolSites,
} from "./languages.ts";
import {
	fetchBlobs,
	fetchCommits,
	listTree,
	locked,
	type Repo,
	readBlobs,
} from "./sources.ts";
import { typescriptSites } from "./tssites.ts";
import { buildGoHelper, helper, NAMES } from "./view.ts";

type Scanner = (request: SitesRequest) => Promise<FoundSymbol[]>;

const scanWith = async (command: string[], request: SitesRequest) =>
	(await helper<{ symbols: FoundSymbol[] }>(command, request)).symbols;

export const SCANNERS: Record<LanguageId, Scanner> = {
	go: async (request) => scanWith([await buildGoHelper(), "sites"], request),
	// -I keeps Python from importing code of the reviewed repository.
	python: (request) =>
		scanWith(["python3", "-I", join(import.meta.dir, "pysites.py")], request),
	typescript: typescriptSites,
};

// Folders of code that is not the repository's own.
const FOREIGN = new Set([
	"vendor",
	"node_modules",
	"third_party",
	"testdata",
	"site-packages",
	"dist",
]);

// A repository with more source files in one language than this shows no
// call sites for it: the first read would fetch every one of them.
const MAX_FILES = 20_000;
// Blobs are read in batches of this size, so only the files that may use a
// module stay in memory.
const BATCH = 500;
// Per declaration, the call sites sent to the page.
const MAX_SITES = 30;
// The lines sent with a call site: up to the start of the function around
// it, and a few below.
const LINES_ABOVE = 20;
const LINES_BELOW = 2;
// The lines above a call site that is in no function.
const LINES_OUTSIDE = 5;

function scanned(path: string) {
	return !path
		.split("/")
		.some((part) => FOREIGN.has(part) || /^\../.test(part));
}

const basename = (path: string) => path.slice(path.lastIndexOf("/") + 1);

// The word an importer of a file must hold: `server` for server.py and
// server.ts, and the folder's name for __init__.py and index.ts.
function importedAs(path: string) {
	const name = basename(path).replace(/(\.d)?\.[a-z]+$/, "");
	return name === "__init__" || name === "index"
		? basename(dirname(path))
		: name;
}

// The path other packages import a Go package by, from the go.mod above it.
// "" without one.
function goImportPath(dir: string, mods: Map<string, string>) {
	for (let at = dir; ; at = dirname(at)) {
		const module = mods.get(at);
		if (module !== undefined) {
			const below = at === "." ? dir : dir.slice(at.length + 1);
			return below && below !== "." ? `${module}/${below}` : module;
		}
		if (at === ".") return "";
	}
}

// The call sites of the modules of an API view. repo is where the sources
// are read from, and changed lists the files the pull request changed.
export async function apiSites(
	repo: Repo,
	headSha: string,
	modules: ApiModule[],
	changed: string[],
): Promise<ApiSites> {
	const out: ApiSites = { headSha, symbols: [], lines: {}, errors: [] };
	const jobs = LANGUAGES.flatMap((language) => {
		const own = modules.filter((m) => m.language === language.id && m.head);
		return own.length > 0 ? [{ language, modules: own }] : [];
	});
	if (jobs.length === 0) return out;

	const requests = await locked(repo, async () => {
		await fetchCommits(repo, [headSha]);
		const tree = await listTree(repo, headSha);
		const sources = jobs.map((job) =>
			[...tree.keys()].filter(
				(path) => job.language.source(basename(path)) && scanned(path),
			),
		);
		const read = sources.map((paths, i) => {
			if (paths.length <= MAX_FILES) return paths;
			out.errors.push(
				`${NAMES[jobs[i].language.id]}: ${paths.length} files are too many to search`,
			);
			return [];
		});
		const ids = (paths: string[]) => paths.map((p) => tree.get(p) as string);
		// One fetch brings every blob that is missing, for all languages.
		const mods = [...tree.keys()].filter((p) => basename(p) === "go.mod");
		const wantsGo = jobs.some((job) => job.language.id === "go");
		await fetchBlobs(repo, [
			...new Set([...read.flatMap(ids), ...(wantsGo ? ids(mods) : [])]),
		]);

		const goMods = new Map<string, string>();
		if (wantsGo) {
			const texts = await readBlobs(repo, ids(mods));
			for (const path of mods) {
				const text = texts.get(tree.get(path) as string) ?? "";
				const name = text.match(/^module\s+"?([^\s"]+)"?/m)?.[1];
				if (name) goMods.set(dirname(path), name);
			}
		}

		const built: (SitesRequest | null)[] = [];
		for (const [i, job] of jobs.entries()) {
			if (read[i].length === 0) {
				built.push(null);
				continue;
			}
			const targets = job.modules.map((module) => {
				const files = (module.head as NonNullable<ApiModule["head"]>).sources;
				return job.language.id === "go"
					? {
							id: module.id,
							files,
							importPath: goImportPath(dirname(module.id), goMods),
						}
					: { id: module.id, files };
			});
			// A file can use a module only if it holds the module's name, or is
			// one of its own files.
			const own = new Set(targets.flatMap((target) => target.files));
			const ownDirs = new Set(
				job.language.id === "go" ? [...own].map(dirname) : [],
			);
			const needles = [
				...new Set(
					targets.flatMap((target) =>
						"importPath" in target
							? target.importPath
								? [`"${target.importPath}"`]
								: []
							: target.files.map(importedAs),
					),
				),
			];
			const files: Record<string, string> = {};
			for (let at = 0; at < read[i].length; at += BATCH) {
				const paths = read[i].slice(at, at + BATCH);
				const texts = await readBlobs(repo, ids(paths));
				for (const path of paths) {
					const text = texts.get(tree.get(path) as string);
					if (text === undefined) continue;
					if (
						own.has(path) ||
						ownDirs.has(dirname(path)) ||
						needles.some((needle) => text.includes(needle))
					)
						files[path] = text;
				}
			}
			built.push({ modules: targets, files, paths: sources[i] });
		}
		return built;
	});

	const inPr = new Set(changed);
	await Promise.all(
		jobs.map(async (job, i) => {
			const request = requests[i];
			if (!request) return;
			// A module's own files, and for Go every file of its directory.
			const own = new Map(
				request.modules.map((module) => [
					module.id,
					new Set(
						job.language.id === "go" ? module.files.map(dirname) : module.files,
					),
				]),
			);
			const isOwn = (module: string, file: string) =>
				own.get(module)?.has(job.language.id === "go" ? dirname(file) : file) ??
				false;
			try {
				const found = await SCANNERS[job.language.id](request);
				for (const symbol of found) {
					const shown = ranked(symbol, inPr, job.language.test, isOwn);
					out.symbols.push(shown);
					for (const site of shown.sites) {
						const text = request.files[site.file]?.split("\n") ?? [];
						// A file that ends in a newline has no line after it.
						if (text.at(-1) === "") text.pop();
						site.last = Math.min(site.last, text.length);
						out.lines[site.file] ??= {};
						for (let line = site.first; line <= site.last; line++)
							out.lines[site.file][line] = text[line - 1];
					}
				}
			} catch (error) {
				out.errors.push(
					`${NAMES[job.language.id]}: ${(error as Error).message}`,
				);
			}
		}),
	);
	out.symbols.sort(
		(a, b) =>
			a.module.localeCompare(b.module) ||
			a.file.localeCompare(b.file) ||
			a.line - b.line,
	);
	return out;
}

// A declaration's call sites as the page shows them: the most telling
// first, each with the lines to show around it.
function ranked(
	symbol: FoundSymbol,
	inPr: Set<string>,
	isTest: (path: string) => boolean,
	isOwn: (module: string, file: string) => boolean,
): SymbolSites {
	const sites = symbol.sites.map((found): CallSite => {
		// From the start of the function around it, when that is near.
		const start = found.start ?? found.line - LINES_OUTSIDE;
		const site: CallSite = {
			file: found.file,
			line: found.line,
			first: Math.max(1, found.line - LINES_ABOVE, Math.min(start, found.line)),
			last: found.line + LINES_BELOW,
		};
		if (found.possible) site.possible = true;
		if (found.within) site.within = found.within;
		if (isTest(found.file)) site.test = true;
		if (inPr.has(found.file)) site.changed = true;
		if (isOwn(symbol.module, found.file)) site.own = true;
		return site;
	});
	// Sure matches before matches by name, code before tests, other modules
	// before the module's own files, and the files the pull request changed
	// before the rest.
	const rank = (site: CallSite) =>
		(site.possible ? 8 : 0) +
		(site.test ? 4 : 0) +
		(site.own ? 2 : 0) +
		(site.changed ? 0 : 1);
	sites.sort(
		(a, b) =>
			rank(a) - rank(b) || a.file.localeCompare(b.file) || a.line - b.line,
	);
	return { ...symbol, sites: sites.slice(0, MAX_SITES), total: sites.length };
}

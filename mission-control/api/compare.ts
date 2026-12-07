// How the review page compares a module's API at the two commits. Whitespace
// does not count, as with `git diff -w`: a reindent, or gofmt aligning a
// struct's fields again after a longer one is added, changes no API.
import { type ParseDiffOptions, parseDiffFromFile } from "@pierre/diffs";
import type { ApiModule, ApiSide } from "./languages.ts";

export const apiText = (side: ApiSide | null) =>
	side ? side.lines.join("\n") : "";

// A line as the comparison sees it.
export const spaceless = (line: string) => line.replace(/\s+/g, "");

const sameText = (a: string, b: string) => spaceless(a) === spaceless(b);

export function moduleStatus(module: ApiModule) {
	if (!module.base) return "added";
	if (!module.head) return "removed";
	const base = module.base.lines;
	const head = module.head.lines;
	return base.length === head.length &&
		base.every((line, i) => sameText(line, head[i]))
		? "unchanged"
		: "modified";
}

// The diff of a module's API. Lines that differ in whitespace only count as
// the same, and show as the head's line. jsdiff takes the comparator, though
// the option's type leaves it out. context: the lines kept around a change.
export function moduleDiff(module: ApiModule, context?: number) {
	const { id, language, base, head } = module;
	const side = (lines: ApiSide | null) =>
		lines && { name: id, lang: language, contents: apiText(lines) };
	const options = {
		comparator: sameText,
		...(context === undefined ? {} : { context }),
	} as ParseDiffOptions;
	return parseDiffFromFile(side(base), side(head), options);
}

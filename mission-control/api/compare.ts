// How the review page compares a module's API at the two commits. Whitespace
// does not count, as with `git diff -w`: gofmt aligning a struct's fields
// again after a longer one is added changes no API. Python's indentation is
// the exception, as it nests a class or method.
import { type ParseDiffOptions, parseDiffFromFile } from "@pierre/diffs";
import type { ApiModule, ApiSide, LanguageId } from "./languages.ts";

export const apiText = (side: ApiSide | null) =>
	side ? side.lines.join("\n") : "";

// A line as the comparison sees it. Python's indentation says what a line
// is nested in, so there it counts; whitespace after it does not, and a
// line of whitespace only reads as empty.
export function lineKey(language: LanguageId): (line: string) => string {
	if (language !== "python") return spaceless;
	return (line) => {
		const text = spaceless(line);
		return text && (line.match(/^\s*/)?.[0] ?? "") + text;
	};
}

const spaceless = (line: string) => line.replace(/\s+/g, "");

export function moduleStatus(module: ApiModule) {
	if (!module.base) return "added";
	if (!module.head) return "removed";
	const key = lineKey(module.language);
	const base = module.base.lines;
	const head = module.head.lines;
	return base.length === head.length &&
		base.every((line, i) => line === head[i] || key(line) === key(head[i]))
		? "unchanged"
		: "modified";
}

// The diff of a module's API. Lines compare by lineKey, so a difference in
// whitespace only, apart from Python's indentation, leaves a line the same,
// shown as the head's line. jsdiff takes the comparator, though the option's
// type leaves it out. context: the lines kept around a change.
export function moduleDiff(module: ApiModule, context?: number) {
	const { id, language, base, head } = module;
	const side = (lines: ApiSide | null) =>
		lines && { name: id, lang: language, contents: apiText(lines) };
	const key = lineKey(language);
	const options = {
		comparator: (a: string, b: string) => key(a) === key(b),
		...(context === undefined ? {} : { context }),
	} as ParseDiffOptions;
	return parseDiffFromFile(side(base), side(head), options);
}

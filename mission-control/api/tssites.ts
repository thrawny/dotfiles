// Finds where the declarations of TypeScript modules are used.
//
// A use is found through the imports of the file it is in:
//
// - `import { start as begin } from "./server"`, then `begin`.
// - `import * as server from "./server"`, then `server.start`.
// - `export { start } from "./server"`: the line itself.
// - In the module's own files, the name itself.
//
// A method is found by its name alone, on any value, in a file that imports
// the module. Such a site is marked possible. `Shop.open` on the class and
// `this.open` inside it are sure.
//
// No type check runs and no tsconfig is read. A path that is not relative,
// such as `@/shop/server`, names a file whose path ends the same way.
import type TS from "typescript5";
import {
	dirname,
	type FoundSite,
	type FoundSymbol,
	type SitesRequest,
} from "./languages.ts";
import { loadCompiler } from "./typescript.ts";

type Sym = FoundSymbol & { seen: Map<string, FoundSite> };

// One module whose uses are looked for.
type Target = {
	id: string;
	files: string[];
	// Per file, its declarations by name. "default" is the default export.
	names: Map<string, Map<string, Sym>>;
	// The methods, by their own name.
	methods: Map<string, Sym[]>;
	order: Sym[];
};

type Found = { target: Target; file: string };

// The function and the class around a node.
type Scope = { within?: string; start?: number; owner?: string };

const EXTENSION = /(\.d)?\.[mc]?[jt]sx?$/;
const stem = (path: string) => path.replace(EXTENSION, "");
const isIndex = (path: string) => /(^|\/)index$/.test(stem(path));

// A path without "." and ".." parts.
function normalize(path: string): string {
	const out: string[] = [];
	for (const part of path.split("/")) {
		if (part === "." || part === "") continue;
		if (part === ".." && out.length > 0 && out[out.length - 1] !== "..")
			out.pop();
		else out.push(part);
	}
	return out.join("/");
}

const endsWithPath = (path: string, tail: string) =>
	path === tail || path.endsWith(`/${tail}`);

function find({ target, file }: Found, name: string): Sym | undefined {
	const own = target.names.get(file)?.get(name);
	if (own) return own;
	// A file that passes a name on from another file of the module.
	for (const other of target.files) {
		const found = target.names.get(other)?.get(name);
		if (found) return found;
	}
	return undefined;
}

class Scanner {
	private targets: Target[] = [];

	constructor(
		private ts: typeof TS,
		private request: SitesRequest,
	) {}

	private parse(path: string): TS.SourceFile {
		const { ts } = this;
		return ts.createSourceFile(
			path,
			this.request.files[path],
			ts.ScriptTarget.ESNext,
			true,
			path.endsWith("x") ? ts.ScriptKind.TSX : ts.ScriptKind.TS,
		);
	}

	private line(source: TS.SourceFile, node: TS.Node): number {
		return source.getLineAndCharacterOfPosition(node.getStart(source)).line + 1;
	}

	// What a module file declares at its top level, and the methods of its
	// classes and interfaces.
	private declare(target: Target, file: string) {
		const { ts } = this;
		const source = this.parse(file);
		const names = new Map<string, Sym>();
		target.names.set(file, names);
		const add = (name: string, node: TS.Node): Sym => {
			const known = names.get(name);
			if (known) return known;
			const symbol: Sym = {
				module: target.id,
				name,
				file,
				line: this.line(source, node),
				sites: [],
				seen: new Map(),
			};
			names.set(name, symbol);
			target.order.push(symbol);
			return symbol;
		};
		for (const node of source.statements) {
			const isDefault =
				ts.canHaveModifiers(node) &&
				ts
					.getModifiers(node)
					?.some((m) => m.kind === ts.SyntaxKind.DefaultKeyword);
			if (ts.isVariableStatement(node)) {
				for (const declaration of node.declarationList.declarations)
					if (ts.isIdentifier(declaration.name))
						add(declaration.name.text, declaration.name);
				continue;
			}
			if (ts.isExportAssignment(node)) {
				const local =
					ts.isIdentifier(node.expression) && names.get(node.expression.text);
				names.set("default", local || add("default", node));
				continue;
			}
			const name = (node as { name?: TS.Node }).name;
			const declares =
				ts.isFunctionDeclaration(node) ||
				ts.isClassDeclaration(node) ||
				ts.isInterfaceDeclaration(node) ||
				ts.isTypeAliasDeclaration(node) ||
				ts.isEnumDeclaration(node) ||
				ts.isModuleDeclaration(node);
			if (!declares) continue;
			const symbol =
				name && ts.isIdentifier(name)
					? add(name.text, name)
					: isDefault
						? add("default", node)
						: undefined;
			if (!symbol) continue;
			if (isDefault) names.set("default", symbol);
			if (!ts.isClassDeclaration(node) && !ts.isInterfaceDeclaration(node))
				continue;
			for (const member of node.members) {
				const method =
					ts.isMethodDeclaration(member) ||
					ts.isMethodSignature(member) ||
					ts.isGetAccessorDeclaration(member) ||
					ts.isSetAccessorDeclaration(member);
				if (!method || !ts.isIdentifier(member.name)) continue;
				const own = add(`${symbol.name}.${member.name.text}`, member.name);
				// An accessor reads as a property, and a property's name alone
				// says too little: every `.message` would match.
				if (!ts.isMethodDeclaration(member) && !ts.isMethodSignature(member))
					continue;
				const list = target.methods.get(member.name.text) ?? [];
				if (!list.includes(own)) list.push(own);
				target.methods.set(member.name.text, list);
			}
		}
	}

	// The module file an import names, if it is one of a target.
	private resolve(from: string, spec: string): Found | null {
		const relative = spec.startsWith(".");
		const wanted = relative
			? [normalize(`${dirname(from)}/${stem(spec)}`)]
			: // An alias such as "@/shop" or "~/shop" stands for some folder.
				[stem(spec), stem(spec).replace(/^[@~#][^/]*\//, "")];
		for (const target of this.targets)
			for (const file of target.files) {
				const path = stem(file);
				const folder = isIndex(file) ? dirname(file) : null;
				for (const name of wanted) {
					if (!name) continue;
					const hit = relative
						? path === name || folder === name
						: endsWithPath(path, name) ||
							(folder !== null && endsWithPath(folder, name));
					if (hit) return { target, file };
				}
			}
		return null;
	}

	// Whether a node is in a signature or a type of its file: the module's
	// API, which the view shows already.
	private inApi(node: TS.Node): boolean {
		const { ts } = this;
		for (let at = node; at.parent; at = at.parent) {
			const parent = at.parent;
			if (
				ts.isInterfaceDeclaration(parent) ||
				ts.isTypeAliasDeclaration(parent)
			)
				return true;
			if (ts.isFunctionLike(parent))
				return (parent as { body?: TS.Node }).body !== at;
		}
		return false;
	}

	private scan(path: string) {
		const { ts } = this;
		const source = this.parse(path);
		// The names the file's imports bind to a declaration, and to a module.
		const bound = new Map<string, Sym>();
		const namespaces = new Map<string, Found>();
		const importLines = new Map<string, number>();
		const used = new Set<string>();
		// The modules the file knows: its own, and the ones it imports from.
		const known = new Set<Target>();
		// The file's own declarations, when it is a module's file.
		let own: Map<string, Sym> | undefined;
		for (const target of this.targets)
			if (target.files.includes(path)) {
				known.add(target);
				own = target.names.get(path);
			}

		const add = (symbol: Sym, line: number, scope: Scope, possible = false) => {
			if (symbol.file === path && symbol.line === line) return;
			const key = `${path}:${line}`;
			const seen = symbol.seen.get(key);
			if (seen) {
				// A sure match on a line beats a match by name.
				if (!possible) delete seen.possible;
				return;
			}
			const site: FoundSite = { file: path, line };
			if (possible) site.possible = true;
			if (scope.within) {
				site.within = scope.within;
				site.start = scope.start;
			}
			symbol.seen.set(key, site);
			symbol.sites.push(site);
		};

		for (const node of source.statements) {
			const from =
				(ts.isImportDeclaration(node) || ts.isExportDeclaration(node)) &&
				node.moduleSpecifier &&
				ts.isStringLiteral(node.moduleSpecifier)
					? this.resolve(path, node.moduleSpecifier.text)
					: null;
			if (!from) continue;
			known.add(from.target);
			const line = this.line(source, node);
			if (ts.isExportDeclaration(node)) {
				// A re-export uses the name on its own line.
				const clause = node.exportClause;
				if (clause && ts.isNamedExports(clause))
					for (const spec of clause.elements) {
						const symbol = find(from, (spec.propertyName ?? spec.name).text);
						if (symbol) add(symbol, this.line(source, spec), {});
					}
				continue;
			}
			if (!ts.isImportDeclaration(node)) continue;
			const bind = (local: string, name: string) => {
				const symbol = find(from, name);
				if (!symbol) return;
				bound.set(local, symbol);
				importLines.set(local, line);
			};
			const clause = node.importClause;
			if (clause?.name) bind(clause.name.text, "default");
			const named = clause?.namedBindings;
			if (named && ts.isNamedImports(named))
				for (const spec of named.elements)
					bind(spec.name.text, (spec.propertyName ?? spec.name).text);
			else if (named) namespaces.set(named.name.text, from);
		}
		if (known.size === 0) return;

		// A method of the class or interface that a name stands for.
		const member = (owner: Sym | undefined, name: string) =>
			owner &&
			this.targets
				.find((target) => target.id === owner.module)
				?.names.get(owner.file)
				?.get(`${owner.name}.${name}`);

		const access = (
			line: number,
			object: TS.Node,
			name: string,
			scope: Scope,
		) => {
			if (ts.isIdentifier(object)) {
				const namespace = namespaces.get(object.text);
				if (namespace) {
					const symbol = find(namespace, name);
					if (symbol) add(symbol, line, scope);
					return;
				}
				const owner = bound.get(object.text) ?? own?.get(object.text);
				const found = member(owner, name);
				if (found) return add(found, line, scope);
			}
			if (object.kind === ts.SyntaxKind.ThisKeyword && scope.owner) {
				const found = member(own?.get(scope.owner), name);
				if (found) add(found, line, scope);
				return;
			}
			for (const target of known)
				for (const symbol of target.methods.get(name) ?? [])
					add(symbol, line, scope, true);
		};

		const visit = (node: TS.Node, scope: Scope) => {
			let inner = scope;
			const named = (node as { name?: TS.Node }).name;
			const title = named && ts.isIdentifier(named) ? named.text : undefined;
			if (ts.isClassLike(node) || ts.isInterfaceDeclaration(node))
				inner = { ...scope, owner: title };
			else if (
				title &&
				(ts.isFunctionDeclaration(node) ||
					ts.isMethodDeclaration(node) ||
					ts.isGetAccessorDeclaration(node) ||
					ts.isSetAccessorDeclaration(node) ||
					(ts.isVariableDeclaration(node) &&
						node.initializer !== undefined &&
						(ts.isArrowFunction(node.initializer) ||
							ts.isFunctionExpression(node.initializer))))
			)
				inner = {
					...scope,
					within:
						scope.owner && !ts.isVariableDeclaration(node)
							? `${scope.owner}.${title}`
							: title,
					start: this.line(source, node),
				};

			if (ts.isPropertyAccessExpression(node))
				access(
					this.line(source, node.name),
					node.expression,
					node.name.text,
					scope,
				);
			else if (ts.isQualifiedName(node))
				access(
					this.line(source, node.right),
					node.left,
					node.right.text,
					scope,
				);
			else if (ts.isIdentifier(node)) {
				const parent = node.parent;
				// The name of a declaration, a property or an import is no use.
				const declares =
					(parent as { name?: TS.Node }).name === node &&
					!ts.isShorthandPropertyAssignment(parent) &&
					!ts.isExportSpecifier(parent);
				const skipped =
					declares ||
					ts.isImportSpecifier(parent) ||
					ts.isImportClause(parent) ||
					ts.isNamespaceImport(parent) ||
					(ts.isQualifiedName(parent) && parent.right === node) ||
					(ts.isBindingElement(parent) && parent.propertyName === node) ||
					(ts.isExportSpecifier(parent) &&
						(parent.parent.parent.moduleSpecifier !== undefined ||
							(parent.propertyName ?? parent.name) !== node));
				if (!skipped) {
					const symbol = bound.get(node.text);
					if (symbol) used.add(node.text);
					const found =
						symbol ?? (this.inApi(node) ? undefined : own?.get(node.text));
					if (found) add(found, this.line(source, node), scope);
				}
			}
			ts.forEachChild(node, (child) => visit(child, inner));
		};
		visit(source, {});

		// A name that is imported and never used is passed on to others.
		for (const [local, line] of importLines)
			if (!used.has(local)) add(bound.get(local) as Sym, line, {});
	}

	run(): FoundSymbol[] {
		const { files } = this.request;
		this.targets = this.request.modules.map((module) => ({
			id: module.id,
			files: module.files.filter((file) => file in files),
			names: new Map(),
			methods: new Map(),
			order: [],
		}));
		for (const target of this.targets)
			for (const file of target.files) this.declare(target, file);
		for (const path of Object.keys(files).sort()) this.scan(path);
		return this.targets.flatMap((target) =>
			target.order
				.filter((symbol) => symbol.sites.length > 0)
				.map(({ seen: _, ...symbol }) => ({
					...symbol,
					sites: symbol.sites.sort(
						(a, b) => a.file.localeCompare(b.file) || a.line - b.line,
					),
				})),
		);
	}
}

export async function typescriptSites(
	request: SitesRequest,
): Promise<FoundSymbol[]> {
	return new Scanner(await loadCompiler(), request).run();
}

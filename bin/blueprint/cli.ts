import { mkdir, realpath, stat } from "node:fs/promises";
import { basename, dirname, join } from "node:path";
import { parseArgs } from "node:util";

const mode = Bun.argv[2];
const { values, positionals } = parseArgs({
	args: Bun.argv.slice(3),
	allowPositionals: true,
	options: {
		help: { type: "boolean", short: "h" },
		out: { type: "string", short: "o" },
		"link-base": { type: "string" },
		jira: { type: "string" },
		"jira-projects": { type: "string" },
		name: { type: "string" },
		port: { type: "string" },
		tailscale: { type: "boolean" },
		internal: { type: "boolean" },
		repos: { type: "string" },
		"exclude-workspace": { type: "string" },
	},
});

async function renderOptions() {
	const { checkJiraURL, parseJiraProjects } = await import("./render.ts");
	if (values["jira-projects"] && !values.jira)
		throw new Error("--jira-projects needs --jira.");
	return {
		linkBase: values["link-base"],
		jira: values.jira
			? {
					url: checkJiraURL(values.jira),
					projects: parseJiraProjects(values["jira-projects"] || ""),
				}
			: undefined,
	};
}

async function main() {
	if (values.help) {
		console.log(
			mode === "render"
				? `Usage: blueprint-html <source.md> [-o output.html] [--link-base URL] [--jira URL [--jira-projects KEYS]]
Render Markdown and Blueprint typed fences to standalone HTML.
Default output: lab/<source-name>.html`
				: `Usage: blueprint-serve [directory] [--name hostname] [--tailscale] [--link-base URL] [--jira URL [--jira-projects KEYS]]
       blueprint-serve [directory] --port 4321
       blueprint-serve --repos <code-folder> [--exclude-workspace NAMES] [--name hostname] [...]

Serve Markdown and HTML with a searchable index, document links, and live refresh.
Uses Portless by default, local-only. --tailscale opts into tailnet sharing.
--port runs directly on loopback without Portless. Directory defaults to lab/.
Hidden directories, dependencies, and symlinks are excluded from discovery.
--jira links Jira keys such as ABC-123 in Markdown prose to URL/ABC-123.
--jira-projects ABC,DEF limits the keys to those projects.
--repos serves the docs of every checkout where an agent session runs in a
Rex pane (or a Herdr pane, without Rex), and on /all/ the docs on origin's
default branch of each git repo directly under the folder.
--exclude-workspace NAMES (comma-separated, default background) skips panes in
Rex sessions or Herdr workspaces with those labels.`,
		);
		return;
	}
	if (positionals.length > 1)
		throw new Error("Expected one directory or source file; see --help.");
	if (mode === "render") {
		if (!positionals[0])
			throw new Error(
				"Expected a source Markdown file; see blueprint-html --help.",
			);
		if (values.name || values.port || values.tailscale || values.internal)
			throw new Error("Server options belong to blueprint-serve.");
		const { render } = await import("./render.ts");
		const source = positionals[0];
		const output =
			values.out ||
			join(
				"lab",
				`${basename(source).replace(/(?:\.blueprint)?\.md$/, "")}.html`,
			);
		if ((await realpath(output).catch(() => null)) === (await realpath(source)))
			throw new Error("Output must differ from the source file.");
		const result = await render(
			await Bun.file(source).text(),
			source,
			await renderOptions(),
		);
		for (const warning of result.warnings)
			console.error(`blueprint-html: warning: ${warning}`);
		await mkdir(dirname(output), { recursive: true });
		await Bun.write(output, result.html);
		console.log(output);
		return;
	}
	if (mode !== "serve") throw new Error("Expected render or serve.");
	if (values.out) throw new Error("--out belongs to blueprint-html.");
	if (values.repos && positionals.length)
		throw new Error("--repos takes the code folder; omit the directory.");
	const root = await realpath(values.repos || positionals[0] || "lab");
	if (!(await stat(root)).isDirectory())
		throw new Error(`Not a directory: ${root}`);
	if (values.port && values.tailscale)
		throw new Error("--tailscale requires Portless; omit --port.");
	if (values.port || values.internal) {
		const port = Number(values.port || Bun.env.PORT);
		if (!Number.isInteger(port) || port < 1 || port > 65535)
			throw new Error("Expected a port between 1 and 65535.");
		const options = await renderOptions();
		if (values.repos) {
			const [{ serveSite }, { reposSite }] = await Promise.all([
				import("./server.ts"),
				import("./repos.ts"),
			]);
			await serveSite(
				reposSite(
					root,
					(values["exclude-workspace"] ?? "background")
						.split(",")
						.filter(Boolean),
				),
				port,
				options,
			);
			return;
		}
		const { serve } = await import("./server.ts");
		await serve(root, port, options);
		return;
	}
	if (!Bun.which("portless"))
		throw new Error(
			"Portless is not installed. Install Portless or run blueprint-serve <directory> --port 4321.",
		);
	const inferred =
		`${basename(dirname(root))}-${basename(root)}`
			.toLowerCase()
			.replace(/[^a-z0-9-]+/g, "-")
			.replace(/^-+|-+$/g, "")
			.slice(0, 63)
			.replace(/-+$/, "") || "blueprints";
	const name = values.name || (values.repos ? "docs" : inferred);
	if (!/^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$/.test(name))
		throw new Error(
			"--name must be a hostname label (letters, digits, hyphens; up to 63 characters).",
		);
	const args = [
		"portless",
		name,
		...(values.tailscale ? ["--tailscale"] : []),
		process.execPath,
		"run",
		"--install=fallback",
		import.meta.path,
		"serve",
		...(values.repos ? ["--repos", root] : [root]),
		"--internal",
	];
	await renderOptions();
	if (values["exclude-workspace"] !== undefined)
		args.push("--exclude-workspace", values["exclude-workspace"]);
	if (values["link-base"]) args.push("--link-base", values["link-base"]);
	if (values.jira) args.push("--jira", values.jira);
	if (values["jira-projects"])
		args.push("--jira-projects", values["jira-projects"]);
	const child = Bun.spawn(args, {
		stdin: "inherit",
		stdout: "inherit",
		stderr: "inherit",
		env: {
			...Bun.env,
			PORTLESS_TAILSCALE: values.tailscale ? "1" : "0",
			PORTLESS_FUNNEL: "0",
			PORTLESS_NGROK: "0",
		},
	});
	const forward = (signal: NodeJS.Signals) => {
		child.kill(signal);
	};
	process.on("SIGINT", () => forward("SIGINT"));
	process.on("SIGTERM", () => forward("SIGTERM"));
	process.exitCode = await child.exited;
}

try {
	await main();
} catch (error) {
	console.error(
		`blueprint-${mode === "render" ? "html" : "serve"}: ${(error as Error).message}`,
	);
	process.exitCode = 1;
}

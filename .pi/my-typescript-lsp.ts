// TypeScript and JavaScript language intelligence for Pi. Wraps the native
// language server of TypeScript 7 (`tsc --lsp --stdio`), one per project root.
// Tools: ts_diagnostics, ts_hover, ts_definition. After a write or edit of a
// TS or JS file, the errors in that file join the tool result. A server that
// times out or exits stays down for the session, so later calls fail fast.
import { type ChildProcess, execFileSync, spawn } from "node:child_process";
import { existsSync, readFileSync } from "node:fs";
import { dirname, extname, join, resolve } from "node:path";
import { pathToFileURL, fileURLToPath } from "node:url";
import { type ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { Type } from "typebox";

const LANGUAGES: Record<string, string> = {
	".ts": "typescript", ".mts": "typescript", ".cts": "typescript", ".tsx": "typescriptreact",
	".js": "javascript", ".mjs": "javascript", ".cjs": "javascript", ".jsx": "javascriptreact",
};
const SEVERITY = ["", "error", "warning", "info", "hint"];

// The project's own tsc comes first, then PATH. Only TypeScript 7 has --lsp.
function findTsc(dir: string): string | undefined {
	const local = [];
	for (let up = resolve(dir); ; up = dirname(up)) {
		local.push(join(up, "node_modules/.bin/tsc"));
		if (dirname(up) === up) break;
	}
	const global = (process.env.PATH ?? "").split(":").map((entry) => join(entry, "tsc"));
	return [...local, ...global].find((path) => {
		try {
			return Number(execFileSync(path, ["--version"], { encoding: "utf-8", timeout: 5000 }).match(/(\d+)\./)?.[1]) >= 7;
		} catch {
			return false;
		}
	});
}

function projectRoot(file: string): string {
	for (let dir = dirname(file); ; dir = dirname(dir)) {
		if (["tsconfig.json", "jsconfig.json", "package.json"].some((name) => existsSync(join(dir, name)))) return dir;
		if (dirname(dir) === dir) return dirname(file);
	}
}

class Server {
	private proc: ChildProcess;
	private buffer = Buffer.alloc(0);
	private nextId = 1;
	private pending = new Map<number, (error: Error | null, result?: any) => void>();
	private versions = new Map<string, number>();
	private stderr = "";
	down?: string;
	reported = false;
	ready: Promise<void>;

	constructor(root: string, tsc: string) {
		this.proc = spawn(tsc, ["--lsp", "--stdio"], { cwd: root, stdio: ["pipe", "pipe", "pipe"] });
		this.proc.stdout!.on("data", (chunk) => this.read(chunk));
		this.proc.stderr!.on("data", (chunk) => (this.stderr = (this.stderr + chunk).slice(-300)));
		this.proc.stdin!.on("error", (error) => this.fail(error.message));
		this.proc.on("error", (error) => this.fail(error.message));
		this.proc.on("exit", (code) => this.fail(`exited with code ${code}`));
		this.ready = this.request("initialize", {
			processId: process.pid,
			rootUri: pathToFileURL(root).href,
			workspaceFolders: [{ uri: pathToFileURL(root).href, name: "root" }],
			capabilities: { textDocument: { hover: { contentFormat: ["plaintext"] } } },
		}).then(() => this.notify("initialized", {}));
		this.ready.catch(() => {});
	}

	// Mark the server down and reject every waiting request.
	private fail(reason: string) {
		if (this.down) return;
		const detail = this.stderr.trim().split("\n").pop();
		this.down = `TypeScript language server unavailable: ${reason}${detail ? ` (${detail})` : ""}. Restart Pi to retry.`;
		this.proc.kill();
		for (const reject of this.pending.values()) reject(new Error(this.down));
		this.pending.clear();
	}

	private send(message: object) {
		if (this.down) return;
		const body = Buffer.from(JSON.stringify({ jsonrpc: "2.0", ...message }));
		this.proc.stdin!.write(`Content-Length: ${body.length}\r\n\r\n`);
		this.proc.stdin!.write(body);
	}

	private read(chunk: Buffer) {
		this.buffer = Buffer.concat([this.buffer, chunk]);
		for (;;) {
			const end = this.buffer.indexOf("\r\n\r\n");
			const length = /Content-Length: (\d+)/i.exec(this.buffer.subarray(0, Math.max(end, 0)).toString())?.[1];
			if (end < 0 || !length || this.buffer.length < end + 4 + Number(length)) return;
			const message = JSON.parse(this.buffer.subarray(end + 4, end + 4 + Number(length)).toString());
			this.buffer = this.buffer.subarray(end + 4 + Number(length));
			if (message.id !== undefined && message.method) {
				this.send({ id: message.id, result: null }); // Refuse server requests.
			} else if (message.id !== undefined) {
				this.pending.get(message.id)?.(null, message.error ? null : message.result);
				this.pending.delete(message.id);
			}
		}
	}

	private notify(method: string, params: object) {
		this.send({ method, params });
	}

	request(method: string, params: object): Promise<any> {
		if (this.down) return Promise.reject(new Error(this.down));
		const id = this.nextId++;
		return new Promise((resolveRequest, rejectRequest) => {
			this.pending.set(id, (error, result) => (error ? rejectRequest(error) : resolveRequest(result)));
			this.send({ id, method, params });
			setTimeout(() => this.pending.has(id) && this.fail("no answer within 30 s"), 30000).unref();
		});
	}

	// Send the file as it is on disk. Return its diagnostics.
	async sync(file: string): Promise<any[]> {
		await this.ready;
		const uri = pathToFileURL(file).href;
		const version = (this.versions.get(uri) ?? 0) + 1;
		const text = readFileSync(file, "utf-8");
		if (version === 1) this.notify("textDocument/didOpen", { textDocument: { uri, version, languageId: LANGUAGES[extname(file)], text } });
		else this.notify("textDocument/didChange", { textDocument: { uri, version }, contentChanges: [{ text }] });
		this.versions.set(uri, version);
		return (await this.request("textDocument/diagnostic", { textDocument: { uri } }))?.items ?? [];
	}

	stop() {
		this.proc.kill();
	}
}

export default function (pi: ExtensionAPI) {
	const missing = "TypeScript 7 is not installed. Run: npm i -g typescript";
	const available = !!findTsc(process.cwd());
	pi.on("session_start", (_event, ctx) => {
		if (!available && ctx.hasUI) ctx.ui.notify(`TypeScript tools are off. ${missing}`, "warning");
	});
	if (!available) return;

	const running = new Map<string, Server>();
	pi.on("session_shutdown", () => running.forEach((server) => server.stop()));
	const serverFor = (file: string) => {
		const root = projectRoot(file);
		if (!running.has(root)) {
			const tsc = findTsc(root);
			if (!tsc) throw new Error(missing);
			running.set(root, new Server(root, tsc));
		}
		return running.get(root)!;
	};
	const locate = (cwd: string, path: string) => {
		const file = resolve(cwd, path);
		if (!LANGUAGES[extname(file)]) throw new Error(`Not a TypeScript or JavaScript file: ${path}`);
		if (!existsSync(file)) throw new Error(`No such file: ${path}`);
		return file;
	};
	const format = (file: string, diagnostics: any[], limit: number) =>
		diagnostics
			.sort((a, b) => (a.severity ?? 1) - (b.severity ?? 1))
			.slice(0, limit)
			.map((d) => `${file}:${d.range.start.line + 1}:${d.range.start.character + 1} ${SEVERITY[d.severity ?? 1]} ${d.message.split("\n")[0]}${d.code ? ` (TS${d.code})` : ""}`)
			.join("\n");
	const text = (value: string) => ({ content: [{ type: "text" as const, text: value }], details: {} });
	const position = {
		path: Type.String({ description: "TypeScript or JavaScript file" }),
		line: Type.Number({ description: "Line, counted from 1" }),
		column: Type.Number({ description: "Column, counted from 1" }),
	};
	const at = (params: { line: number; column: number }) => ({ line: params.line - 1, character: params.column - 1 });

	pi.registerTool({
		name: "ts_diagnostics",
		label: "TS diagnostics",
		description: "List TypeScript errors and warnings for one file, from the language server.",
		parameters: Type.Object({ path: Type.String({ description: "TypeScript or JavaScript file" }) }),
		async execute(_id, params, _signal, _onUpdate, ctx) {
			const file = locate(ctx.cwd, params.path);
			const diagnostics = await serverFor(file).sync(file);
			return text(diagnostics.length ? format(params.path, diagnostics, 50) : `No diagnostics in ${params.path}`);
		},
	});

	pi.registerTool({
		name: "ts_hover",
		label: "TS hover",
		description: "Show the type and documentation of the symbol at a position.",
		parameters: Type.Object(position),
		async execute(_id, params, _signal, _onUpdate, ctx) {
			const file = locate(ctx.cwd, params.path);
			const server = serverFor(file);
			await server.sync(file);
			const hover = await server.request("textDocument/hover", { textDocument: { uri: pathToFileURL(file).href }, position: at(params) });
			const contents = hover?.contents;
			const value = typeof contents === "string" ? contents : Array.isArray(contents) ? contents.map((c: any) => c.value ?? c).join("\n") : contents?.value;
			return text(value || "No hover information");
		},
	});

	pi.registerTool({
		name: "ts_definition",
		label: "TS definition",
		description: "Find where the symbol at a position is defined.",
		parameters: Type.Object(position),
		async execute(_id, params, _signal, _onUpdate, ctx) {
			const file = locate(ctx.cwd, params.path);
			const server = serverFor(file);
			await server.sync(file);
			const result = await server.request("textDocument/definition", { textDocument: { uri: pathToFileURL(file).href }, position: at(params) });
			const places = ([] as any[]).concat(result ?? []).map((place) => {
				const uri = place.uri ?? place.targetUri;
				const start = (place.range ?? place.targetSelectionRange).start;
				return `${fileURLToPath(uri)}:${start.line + 1}:${start.character + 1}`;
			});
			return text(places.length ? places.join("\n") : "No definition found");
		},
	});

	pi.on("tool_result", async (event, ctx) => {
		if ((event.toolName !== "write" && event.toolName !== "edit") || event.isError) return;
		const path = (event.input as { path?: string }).path;
		if (!path || !LANGUAGES[extname(path)]) return;
		const file = resolve(ctx.cwd, path);
		const server = serverFor(file);
		if (server.reported) return;
		let errors;
		try {
			errors = (await server.sync(file)).filter((d) => (d.severity ?? 1) === 1);
		} catch (error) {
			server.reported = true;
			return { content: [...event.content, { type: "text", text: `\n${(error as Error).message}` }] };
		}
		if (!errors.length) return;
		return { content: [...event.content, { type: "text", text: `\nTypeScript errors:\n${format(path, errors, 10)}` }] };
	});
}

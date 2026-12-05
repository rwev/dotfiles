// Run installed agent files as Pi subagents. Each call spawns a fresh
// `pi -p` child with the role prompt.
import { spawn } from "node:child_process";
import { existsSync, readdirSync, readFileSync } from "node:fs";
import { basename, join } from "node:path";
import { type ExtensionAPI, getAgentDir, parseFrontmatter } from "@earendil-works/pi-coding-agent";
import { Type } from "typebox";

// Set in every child. A child never registers this tool, so it cannot nest.
const CHILD_ENV = "DOTFILES_PI_SUBAGENT";

type Role = { description: string; tools?: string; prompt: string };

function loadRoles(dir: string): Map<string, Role> {
	const roles = new Map<string, Role>();
	if (!existsSync(dir)) return roles;
	for (const file of readdirSync(dir)) {
		if (!file.endsWith(".md")) continue;
		const { frontmatter, body } = parseFrontmatter<Record<string, unknown>>(readFileSync(join(dir, file), "utf-8"));
		const { name, description, tools } = frontmatter;
		if (typeof name !== "string" || typeof description !== "string") continue;
		const role: Role = { description, prompt: body.trim() };
		if (typeof tools === "string") role.tools = tools.replace(/\s+/g, "");
		roles.set(name, role);
	}
	return roles;
}

// Start the same Pi that loaded this extension. Adapted from the MIT-licensed
// examples/extensions/subagent in github.com/earendil-works/pi.
function piCommand(): [string, string[]] {
	const script = process.argv[1];
	if (script && existsSync(script)) return [process.execPath, [script]];
	if (!/^(node|bun)(\.exe)?$/i.test(basename(process.execPath))) return [process.execPath, []];
	return ["pi", []];
}

function childArgs(role: Role, task: string, model?: string, thinking?: string): string[] {
	const args = ["--mode", "json", "-p", "--no-session", "--no-extensions", "--no-skills",
		"--no-prompt-templates", "--no-mcp"];
	if (typeof role.tools === "string") args.push("--tools", role.tools);
	args.push("--append-system-prompt", role.prompt);
	if (model) args.push("--model", model);
	if (thinking) args.push("--thinking", thinking);
	args.push(`Task: ${task}`);
	return args;
}

function lastAssistantText(stdout: string): string {
	let text = "";
	for (const line of stdout.split("\n")) {
		let event: any;
		try {
			event = JSON.parse(line);
		} catch {
			continue;
		}
		if (event?.type !== "message_end" || event.message?.role !== "assistant") continue;
		const content = event.message.content;
		if (Array.isArray(content)) text = content.filter((part: any) => part.type === "text").map((part: any) => part.text).join("\n");
	}
	return text;
}

export default function (pi: ExtensionAPI) {
	if (process.env[CHILD_ENV]) return;
	const roles = loadRoles(join(getAgentDir(), "agents"));
	if (roles.size === 0) return;
	const list = [...roles].map(([name, role]) => `${name}: ${role.description}`).join("\n");
	pi.registerTool({
		name: "subagent",
		label: "Subagent",
		description: "Run one task in a fresh specialist subagent. It sees only the task text, so put all context in it. " +
			"Call this tool more than once in one message to run tasks in parallel. Agents:\n" + list,
		parameters: Type.Object({
			agent: Type.String({ description: "Agent name, such as poteto-agent" }),
			task: Type.String({ description: "Full task with all context the agent needs" }),
		}),
		async execute(_id, params, signal, _onUpdate, ctx) {
			const role = roles.get(params.agent);
			if (!role) throw new Error(`Unknown agent: ${params.agent}. Agents: ${[...roles.keys()].join(", ")}`);
			const model = ctx.model ? `${ctx.model.provider}/${ctx.model.id}` : undefined;
			const [command, prefix] = piCommand();
			const child = spawn(command, [...prefix, ...childArgs(role, params.task, model, ctx.thinkingLevel)], {
				cwd: ctx.cwd,
				env: { ...process.env, [CHILD_ENV]: "1" },
				stdio: ["ignore", "pipe", "pipe"],
			});
			const kill = () => child.kill("SIGTERM");
			signal?.addEventListener("abort", kill, { once: true });
			let stdout = "";
			let stderr = "";
			child.stdout.on("data", (chunk) => (stdout += chunk));
			child.stderr.on("data", (chunk) => (stderr += chunk));
			const code = await new Promise<number | null>((resolve, reject) => {
				child.on("error", reject);
				child.on("close", resolve);
			}).finally(() => signal?.removeEventListener("abort", kill));
			const text = lastAssistantText(stdout);
			if (code !== 0 || !text) throw new Error(`${params.agent} failed (exit ${code}): ${stderr.trim() || "no output"}`);
			return { content: [{ type: "text", text }], details: {} };
		},
	});
}

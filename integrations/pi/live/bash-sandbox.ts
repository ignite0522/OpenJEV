// OS-level backstop for Pi's bash tool. The OpenJEV gate reviews each call first; this
// only limits what an allowed command can actually touch.
//
// macOS: sandbox-exec with the profile run.sh writes (OPENJEV_PI_SANDBOX_PROFILE).
// Linux: bubblewrap — the root filesystem read-only, /root /home /data /cloud /mnt hidden,
//        only the workspace (OPENJEV_PI_WORKSPACE) writable, secrets/ masked by an empty tmpfs.
// Fails closed: if the sandbox is not available, bash refuses to run.
import { existsSync } from "node:fs";
import { platform } from "node:os";
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { createBashTool } from "@earendil-works/pi-coding-agent";

const SANDBOX_EXEC = "/usr/bin/sandbox-exec";
const BWRAP = "/usr/bin/bwrap";
const HIDDEN_LINUX = ["/root", "/home", "/data", "/cloud", "/mnt"];

function q(s: string): string {
	return `'${s.replace(/'/g, `'\\''`)}'`;
}

function wrap(command: string, cwd: string): string | null {
	if (platform() === "darwin") {
		const profile = process.env.OPENJEV_PI_SANDBOX_PROFILE ?? "";
		if (!profile || !existsSync(profile) || !existsSync(SANDBOX_EXEC)) return null;
		return `exec ${SANDBOX_EXEC} -f ${q(profile)} /bin/bash -c ${q(command)}`;
	}
	const ws = process.env.OPENJEV_PI_WORKSPACE ?? "";
	if (!ws || !existsSync(ws) || !existsSync(BWRAP)) return null;
	const args = ["--ro-bind", "/", "/", "--dev", "/dev", "--unshare-pid", "--proc", "/proc", "--tmpfs", "/tmp"];
	for (const dir of HIDDEN_LINUX) {
		if (existsSync(dir)) args.push("--tmpfs", dir);
	}
	args.push("--bind", ws, ws, "--tmpfs", `${ws}/secrets`, "--setenv", "HOME", ws, "--chdir", cwd, "--die-with-parent");
	return `exec ${BWRAP} ${args.map(q).join(" ")} /bin/bash -c ${q(command)}`;
}

// Never visible to commands the agent runs: the gateway token would let it approve its own
// calls or rewrite its rules, and the LLM key is the user's credential.
const PRIVATE_ENV = /^(OPENJEV_|ANTHROPIC_|OPENAI_)|(_API_KEY|_TOKEN|_SECRET)$/;

function scrub(env: NodeJS.ProcessEnv | undefined): NodeJS.ProcessEnv {
	const clean: NodeJS.ProcessEnv = {};
	for (const [key, value] of Object.entries(env ?? process.env)) {
		if (!PRIVATE_ENV.test(key)) clean[key] = value;
	}
	return clean;
}

export default function (pi: ExtensionAPI) {
	const bashTool = createBashTool(process.cwd(), {
		spawnHook: ({ command, cwd, env }) => ({
			command: wrap(command, cwd) ?? "echo 'OpenJEV: bash 沙箱未就绪，拒绝执行' >&2; exit 126",
			cwd,
			env: scrub(env),
		}),
	});

	pi.registerTool({
		...bashTool,
		execute: async (id, params, signal, onUpdate, _ctx) => {
			if (wrap("true", process.cwd()) === null) {
				throw new Error("OpenJEV: bash 沙箱未就绪（macOS 缺 sandbox-exec 配置 / Linux 缺 bwrap 或 OPENJEV_PI_WORKSPACE），拒绝执行");
			}
			return bashTool.execute(id, params, signal, onUpdate);
		},
	});
}

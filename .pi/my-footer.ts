// One-line footer in the same order as the Claude statusline:
//   <model> · <dir> · <branch> · $<session cost> · <N>% ctx
// Pi does not report Claude's line counts or session limit.
import { basename } from "node:path";
import { type ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { truncateToWidth } from "@earendil-works/pi-tui";

export default function (pi: ExtensionAPI) {
	pi.on("session_start", (_event, ctx) => {
		if (!ctx.hasUI) return;
		ctx.ui.setFooter((tui, theme, footerData) => ({
			dispose: footerData.onBranchChange(() => tui.requestRender()),
			invalidate() {},
			render(width: number): string[] {
				let cost = 0;
				for (const entry of ctx.sessionManager.getEntries() as any[]) {
					cost += (entry.type === "message" ? entry.message.usage : entry.usage)?.cost?.total ?? 0;
				}
				const percent = ctx.getContextUsage()?.percent;
				const thinking = pi.getThinkingLevel();
				const segments = [
					ctx.model && theme.fg("accent", ctx.model.id + (thinking === "off" ? "" : ` (${thinking})`)),
					theme.fg("text", basename(ctx.cwd)),
					footerData.getGitBranch() && theme.fg("success", footerData.getGitBranch()!),
					cost > 0 && theme.fg("muted", `$${cost.toFixed(3)}`),
					typeof percent === "number" &&
						theme.fg(percent > 90 ? "error" : percent > 70 ? "warning" : "muted", `${percent.toFixed(0)}% ctx`),
					...footerData.getExtensionStatuses().values(),
				];
				return [truncateToWidth(segments.filter(Boolean).join(theme.fg("dim", " · ")), width)];
			},
		}));
	});
}

/**
 * Pi extension for the e2e tests. Both `e2e/default` and `e2e/scripted` answer
 * from a script without calling a provider.
 *
 * When the latest user message starts with `bash: CMD`, the model calls the
 * bash tool with CMD. When the message is `dialog`, the model calls the
 * `e2e_dialog` tool to open a confirm dialog. Otherwise the model replies with
 * a JSON report of the user messages, tool results, active tools, thinking
 * level and system prompt. The tests read the report to check that the
 * options multi_agent.py passes to pi take effect.
 */

import {
	createFauxCore,
	fauxAssistantMessage,
	fauxToolCall,
	type Message,
	Type,
} from "@earendil-works/pi-ai";
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";

function textOf(message: Message): string {
	const content = message.content;
	if (typeof content === "string") return content;
	return content
		.map((part) => (part.type === "text" ? part.text : ""))
		.join("");
}

export default function (pi: ExtensionAPI) {
	let systemPrompt = "";
	pi.on("before_agent_start", (event) => {
		systemPrompt = event.systemPrompt;
	});

	pi.registerTool({
		name: "e2e_dialog",
		label: "E2E dialog",
		description: "Opens a confirm dialog and returns the answer.",
		parameters: Type.Object({}),
		async execute(_toolCallId, _params, _signal, _onUpdate, ctx) {
			const confirmed = await ctx.ui.confirm("E2E dialog", "Continue?");
			return {
				content: [{ type: "text", text: `confirmed: ${confirmed}` }],
				details: {},
			};
		},
	});

	const models = [
		{ id: "default", name: "Default" },
		{ id: "scripted", name: "Scripted" },
	];
	const core = createFauxCore({ provider: "e2e", models });
	const respond = (context: { messages: Message[] }) => {
		const messages = context.messages;
		const last = messages[messages.length - 1];
		if (last?.role === "user") {
			const text = textOf(last);
			if (text.startsWith("bash: ")) {
				return fauxAssistantMessage(fauxToolCall("bash", { command: text.slice(6) }), {
					stopReason: "toolUse",
				});
			}
			if (text === "dialog") {
				return fauxAssistantMessage(fauxToolCall("e2e_dialog", {}), { stopReason: "toolUse" });
			}
		}
		const report = {
			prompts: messages.filter((m) => m.role === "user").map(textOf),
			toolResults: messages.filter((m) => m.role === "toolResult").map(textOf),
			tools: pi.getActiveTools(),
			thinking: pi.getThinkingLevel(),
			systemPrompt,
		};
		return fauxAssistantMessage(JSON.stringify(report));
	};

	pi.registerProvider("e2e", {
		baseUrl: "http://localhost",
		apiKey: "unused",
		api: core.api,
		models: models.map((model) => ({
			...model,
			reasoning: true,
			input: ["text"],
			cost: { input: 0, output: 0, cacheRead: 0, cacheWrite: 0 },
			contextWindow: 100000,
			maxTokens: 1000,
		})),
		streamSimple: (model, context, options) => {
			core.setResponses([respond]);
			return core.streamSimple(model, context, options);
		},
	});
}

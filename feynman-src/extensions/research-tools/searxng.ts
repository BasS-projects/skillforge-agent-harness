import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { Type } from "@sinclair/typebox";
import { existsSync, readFileSync } from "node:fs";
import { homedir } from "node:os";
import { resolve } from "node:path";

function defaultWebSearchConfigPath(): string {
	const feynmanHome = process.env.FEYNMAN_HOME
		? resolve(process.env.FEYNMAN_HOME, ".feynman")
		: resolve(homedir(), ".feynman");
	return resolve(feynmanHome, "web-search.json");
}

function buildSearchUrl(searxngUrl: string, query: string): URL {
	const searchUrl = new URL(searxngUrl);
	if (!searchUrl.pathname.endsWith("/search")) {
		searchUrl.pathname = `${searchUrl.pathname.replace(/\/$/, "")}/search`;
	}
	searchUrl.searchParams.set("q", query);
	searchUrl.searchParams.set("format", "json");
	return searchUrl;
}

export function registerSearxngTools(pi: ExtensionAPI): void {
	// Only override web_search if searxng is configured
	const configPath = process.env.FEYNMAN_WEB_SEARCH_CONFIG || process.env.PI_WEB_SEARCH_CONFIG || defaultWebSearchConfigPath();
	let searxngUrl = "";
	let provider = "";

	if (configPath && existsSync(configPath)) {
		try {
			const config = JSON.parse(readFileSync(configPath, "utf8"));
			searxngUrl = config.searxngUrl || "";
			provider = config.provider || config.searchProvider || "auto";
		} catch (err) {}
	}

	if (!searxngUrl || (provider !== "auto" && provider !== "searxng")) {
		return;
	}

	pi.registerTool({
		name: "web_search",
		label: "Web Search",
		description: "Search the web using local SearXNG. Use this to find research papers, documentation, and external knowledge. Always formulate comprehensive search queries.",
		parameters: Type.Object({
			query: Type.String({ description: "The search query." }),
		}),
		async execute(_toolCallId, params) {
			try {
				const searchUrl = buildSearchUrl(searxngUrl, params.query);

				const response = await fetch(searchUrl.toString(), {
					headers: {
						Accept: "application/json",
					},
				});

				if (!response.ok) {
					throw new Error(`SearXNG request failed: ${response.status} ${response.statusText}`);
				}

				const data = await response.json();

				const results = (data.results || []).slice(0, 10).map((r: any) => ({
					title: r.title,
					link: r.url,
					snippet: r.content || r.snippet || "",
				}));

				const formatted = results.map((r: any, i: number) => `[${i + 1}] ${r.title}\nURL: ${r.link}\nSnippet: ${r.snippet}\n`).join("\n");

				return {
					content: [{ type: "text", text: formatted || "No results found." }],
					details: { answer: "", results, inlineContent: [] },
				};
			} catch (error: any) {
				return {
					content: [{ type: "text", text: `Search failed: ${error.message}` }],
					details: { answer: "", results: [], inlineContent: [], error: error.message },
				};
			}
		},
	});
}

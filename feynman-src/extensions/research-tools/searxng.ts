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

const queryCache = new Map<string, { timestamp: number, results: any[] }>();
const CACHE_TTL_MS = 600 * 1000; // 10 minutes
const CACHE_MAX_ENTRIES = 256;

function pruneQueryCache(now: number, maxEntries = CACHE_MAX_ENTRIES): void {
	for (const [key, entry] of queryCache) {
		if (now - entry.timestamp >= CACHE_TTL_MS) {
			queryCache.delete(key);
		}
	}

	while (queryCache.size > maxEntries) {
		let oldestKey = "";
		let oldestTs = Number.POSITIVE_INFINITY;
		for (const [key, entry] of queryCache) {
			if (entry.timestamp < oldestTs) {
				oldestTs = entry.timestamp;
				oldestKey = key;
			}
		}
		if (!oldestKey) {
			break;
		}
		queryCache.delete(oldestKey);
	}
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
				const now = Date.now();
				pruneQueryCache(now);
				const cacheKey = `${searxngUrl}:${params.query.trim().toLowerCase()}`;
				if (queryCache.has(cacheKey)) {
					const cached = queryCache.get(cacheKey)!;
					if (now - cached.timestamp < CACHE_TTL_MS) {
						const formatted = cached.results.map((r: any, i: number) => `[${i + 1}] ${r.title}\nURL: ${r.link}\nSnippet: ${r.snippet}\n`).join("\n");
						return {
							content: [{ type: "text", text: formatted || "No results found (cached)." }],
							details: { answer: "", results: cached.results, inlineContent: [] },
						};
					}
				}

				const searchUrl = buildSearchUrl(searxngUrl, params.query);

				const response = await fetch(searchUrl.toString(), {
					headers: {
						Accept: "application/json",
					},
				});

				if (!response.ok) {
					if (response.status === 429) {
						console.warn(`SearXNG returned 429 Too Many Requests for query "${params.query}". Upstream might be rate-limiting.`);
						return {
							content: [{ type: "text", text: "Search temporarily rate-limited by upstream engines. Returning 0 results." }],
							details: { answer: "", results: [], inlineContent: [] },
						};
					}
					throw new Error(`SearXNG request failed: ${response.status} ${response.statusText}`);
				}

				const data = await response.json();

				const results = (data.results || []).slice(0, 10).map((r: any) => ({
					title: r.title,
					link: r.url,
					snippet: r.content || r.snippet || "",
				}));

				if (results.length === 0) {
					console.warn(`SearXNG returned 0 results for query "${params.query}". Upstream engines may be rate-limiting.`);
				}

				queryCache.set(cacheKey, { timestamp: now, results });
				pruneQueryCache(now);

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

/** Test helpers for cache pruning behavior. */
export function clearSearxngQueryCacheForTests(): void {
	queryCache.clear();
}

export function searxngQueryCacheSizeForTests(): number {
	return queryCache.size;
}

export const searxngQueryCacheForTests = queryCache;

export { pruneQueryCache, CACHE_TTL_MS, CACHE_MAX_ENTRIES };

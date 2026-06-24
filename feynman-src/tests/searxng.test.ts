import test from "node:test";
import assert from "node:assert/strict";
import { mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

import {
	registerSearxngTools,
	pruneQueryCache,
	clearSearxngQueryCacheForTests,
	searxngQueryCacheSizeForTests,
	searxngQueryCacheForTests,
	CACHE_TTL_MS,
} from "../extensions/research-tools/searxng.js";

test("searxng registerSearxngTools registers web_search when searxng provider is configured", async () => {
	const root = mkdtempSync(join(tmpdir(), "feynman-searxng-test-"));
	const configPath = join(root, "web-search.json");
	writeFileSync(configPath, JSON.stringify({
		provider: "searxng",
		searxngUrl: "http://127.0.0.1:8080/search"
	}));

	process.env.FEYNMAN_WEB_SEARCH_CONFIG = configPath;

	let registeredTool: any = null;
	const mockPi = {
		registerTool: (tool: any) => {
			registeredTool = tool;
		}
	};

	registerSearxngTools(mockPi as any);
	assert.ok(registeredTool, "expected tool to be registered");
	assert.equal(registeredTool.name, "web_search");

	// Test execute success
	const originalFetch = global.fetch;
	try {
		global.fetch = async (url: any, options: any) => {
			assert.ok(url.toString().includes("q=test+query"));
			assert.ok(url.toString().includes("format=json"));
			return {
				ok: true,
				json: async () => ({
					results: [
						{ title: "Test Result", url: "https://example.com", content: "Test snippet" }
					]
				})
			} as any;
		};

		const result = await registeredTool.execute("call_1", { query: "test query" });
		assert.equal(result.details.results.length, 1);
		assert.equal(result.details.results[0].title, "Test Result");
		assert.equal(result.details.results[0].link, "https://example.com");
		assert.equal(result.details.results[0].snippet, "Test snippet");
		assert.match(result.content[0].text, /Test Result/);
	} finally {
		global.fetch = originalFetch;
	}
});

test("searxng registerSearxngTools execute handles failed fetch", async () => {
	const root = mkdtempSync(join(tmpdir(), "feynman-searxng-test-"));
	const configPath = join(root, "web-search.json");
	writeFileSync(configPath, JSON.stringify({
		provider: "searxng",
		searxngUrl: "http://127.0.0.1:8080/search"
	}));

	process.env.FEYNMAN_WEB_SEARCH_CONFIG = configPath;

	let registeredTool: any = null;
	const mockPi = {
		registerTool: (tool: any) => {
			registeredTool = tool;
		}
	};

	registerSearxngTools(mockPi as any);
	assert.ok(registeredTool);

	const originalFetch = global.fetch;
	try {
		global.fetch = async () => {
			return {
				ok: false,
				status: 500,
				statusText: "Internal Server Error"
			} as any;
		};

		const result = await registeredTool.execute("call_1", { query: "failed query" });
		assert.match(result.content[0].text, /Search failed: SearXNG request failed: 500 Internal Server Error/);
		assert.equal(result.details.error, "SearXNG request failed: 500 Internal Server Error");
	} finally {
		global.fetch = originalFetch;
	}
});

test("searxng registerSearxngTools caches repeated queries", async () => {
	const root = mkdtempSync(join(tmpdir(), "feynman-searxng-test-"));
	const configPath = join(root, "web-search.json");
	writeFileSync(configPath, JSON.stringify({
		provider: "searxng",
		searxngUrl: `http://127.0.0.1:8080/${root.split("/").pop()}/search`
	}));

	process.env.FEYNMAN_WEB_SEARCH_CONFIG = configPath;

	let registeredTool: any = null;
	const mockPi = {
		registerTool: (tool: any) => {
			registeredTool = tool;
		}
	};

	registerSearxngTools(mockPi as any);
	assert.ok(registeredTool);

	const originalFetch = global.fetch;
	let requestCount = 0;
	try {
		global.fetch = async () => {
			requestCount += 1;
			return {
				ok: true,
				json: async () => ({
					results: [
						{ title: "Cached Result", url: "https://example.com", content: "Cached snippet" }
					]
				})
			} as any;
		};

		const first = await registeredTool.execute("call_1", { query: "Cache Me" });
		const second = await registeredTool.execute("call_2", { query: " cache me " });

		assert.equal(requestCount, 1);
		assert.deepEqual(second.details.results, first.details.results);
	} finally {
		global.fetch = originalFetch;
	}
});

test("searxng registerSearxngTools handles 429 without throwing", async () => {
	const root = mkdtempSync(join(tmpdir(), "feynman-searxng-test-"));
	const configPath = join(root, "web-search.json");
	writeFileSync(configPath, JSON.stringify({
		provider: "searxng",
		searxngUrl: `http://127.0.0.1:8080/${root.split("/").pop()}/search`
	}));

	process.env.FEYNMAN_WEB_SEARCH_CONFIG = configPath;

	let registeredTool: any = null;
	const mockPi = {
		registerTool: (tool: any) => {
			registeredTool = tool;
		}
	};

	registerSearxngTools(mockPi as any);
	assert.ok(registeredTool);

	const originalFetch = global.fetch;
	try {
		global.fetch = async () => ({
			ok: false,
			status: 429,
			statusText: "Too Many Requests"
		}) as any;

		const result = await registeredTool.execute("call_1", { query: "rate limited" });

		assert.equal(result.details.results.length, 0);
		assert.match(result.content[0].text, /temporarily rate-limited/);
	} finally {
		global.fetch = originalFetch;
	}
});

test("searxng pruneQueryCache drops expired entries", () => {
	clearSearxngQueryCacheForTests();
	const now = Date.now();
	searxngQueryCacheForTests.set("old", {
		timestamp: now - CACHE_TTL_MS - 1,
		results: [{ title: "Old", link: "https://example.com", snippet: "old" }],
	});
	searxngQueryCacheForTests.set("fresh", {
		timestamp: now,
		results: [{ title: "Fresh", link: "https://example.com", snippet: "fresh" }],
	});

	pruneQueryCache(now);

	assert.equal(searxngQueryCacheForTests.has("old"), false);
	assert.equal(searxngQueryCacheForTests.has("fresh"), true);
	assert.equal(searxngQueryCacheSizeForTests(), 1);
});

test("searxng pruneQueryCache evicts oldest entries when over max", () => {
	clearSearxngQueryCacheForTests();
	const now = Date.now();
	searxngQueryCacheForTests.set("one", { timestamp: now - 3000, results: [] });
	searxngQueryCacheForTests.set("two", { timestamp: now - 2000, results: [] });
	searxngQueryCacheForTests.set("three", { timestamp: now - 1000, results: [] });

	pruneQueryCache(now, 2);

	assert.equal(searxngQueryCacheSizeForTests(), 2);
	assert.equal(searxngQueryCacheForTests.has("one"), false);
	assert.equal(searxngQueryCacheForTests.has("two"), true);
	assert.equal(searxngQueryCacheForTests.has("three"), true);
});

test("searxng registerSearxngTools does not register tool if provider is not searxng", () => {
	const root = mkdtempSync(join(tmpdir(), "feynman-searxng-test-"));
	const configPath = join(root, "web-search.json");
	writeFileSync(configPath, JSON.stringify({
		provider: "exa",
		searxngUrl: "http://127.0.0.1:8080/search"
	}));

	process.env.FEYNMAN_WEB_SEARCH_CONFIG = configPath;

	let registeredTool: any = null;
	const mockPi = {
		registerTool: (tool: any) => {
			registeredTool = tool;
		}
	};

	registerSearxngTools(mockPi as any);
	assert.equal(registeredTool, null, "expected tool NOT to be registered");
});

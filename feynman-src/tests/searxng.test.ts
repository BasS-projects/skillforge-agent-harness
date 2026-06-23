import test from "node:test";
import assert from "node:assert/strict";
import { mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

import { registerSearxngTools } from "../extensions/research-tools/searxng.js";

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

		const result = await registeredTool.execute("call_1", { query: "test query" });
		assert.match(result.content[0].text, /Search failed: SearXNG request failed: 500 Internal Server Error/);
		assert.equal(result.details.error, "SearXNG request failed: 500 Internal Server Error");
	} finally {
		global.fetch = originalFetch;
	}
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

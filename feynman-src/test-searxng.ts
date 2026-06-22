import { searxngProvider } from './extensions/research-tools/searxng';

async function main() {
    const provider = searxngProvider("http://127.0.0.1:18084/search");
    const result = await provider.search("Latest advancements in fast LLM inference");
    console.log(JSON.stringify(result, null, 2));
}

main().catch(console.error);

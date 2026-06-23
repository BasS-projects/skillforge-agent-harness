const express = require('express');
const { spawn, spawnSync } = require('child_process');
const bodyParser = require('body-parser');

const app = express();
app.use(bodyParser.json());

const env = {
    ...process.env,
    FEYNMAN_SKIP_VERSION_CHECK: '1',
    FEYNMAN_HOME: process.env.FEYNMAN_HOME || '/root',
    FEYNMAN_WEB_SEARCH_CONFIG: process.env.FEYNMAN_WEB_SEARCH_CONFIG || '/root/.feynman/web-search.json'
};

// Configure searxng on startup
console.log('Configuring Feynman to use SearXNG...');
const searxngUrl = process.env.SEARXNG_BASE_URL || 'http://searxng:8080';
const configRes = spawnSync('npx', ['tsx', 'src/index.ts', 'search', 'set', 'searxng', searxngUrl], {
    cwd: '/app/feynman-src',
    env
});
console.log(configRes.stdout.toString());

// Configure model to use Litellm (using openai/gpt-4o-mini as fallback to match docker-compose default)
console.log('Configuring Feynman to use Litellm model...');
const modelName = process.env.LITELLM_ASSISTANT_MODEL || 'openai/gpt-4o-mini';
const configModel = spawnSync('npx', ['tsx', 'src/index.ts', 'model', 'set', modelName], {
    cwd: '/app/feynman-src',
    env
});
console.log(configModel.stdout.toString());

const UNATTENDED_SUFFIX =
    ' [Unattended backend run from the OpenWebUI pipeline sidecar. Continue immediately after writing the plan; do not ask for confirmation.]';

app.get('/health', (_req, res) => {
    res.json({ status: 'ok' });
});

app.post('/deepresearch', (req, res) => {
    const topic = req.body.topic;
    if (!topic) {
        return res.status(400).json({ error: 'Missing topic' });
    }

    console.log(`Starting deep research for topic: ${topic}`);

    const prompt = `/deepresearch ${topic}${UNATTENDED_SUFFIX}`;

    const child = spawn('npx', ['tsx', 'src/index.ts', '--prompt', prompt], {
        cwd: '/app/feynman-src',
        env
    });

    let output = '';

    child.stdout.on('data', data => {
        const text = data.toString();
        output += text;
        process.stdout.write(text);
    });

    child.stderr.on('data', data => {
        const text = data.toString();
        output += text;
        process.stderr.write(text);
    });

    child.on('close', code => {
        console.log(`Feynman process exited with code ${code}`);
        res.json({ result: output, code });
    });
});

app.listen(8000, '0.0.0.0', () => {
    console.log('Feynman sidecar listening on port 8000');
});

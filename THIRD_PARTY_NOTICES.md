# Third-Party Notices

## Feynman

`feynman-src/` contains a vendored and locally modified snapshot of
[companion-inc/feynman](https://github.com/companion-inc/feynman):

- Upstream release: `v0.3.3`
- Upstream commit: `04d92f5de121d6d6051634cd4efbddd4c5b990ed`
- License: MIT
- Upstream copyright: Copyright (c) 2026 Companion, Inc.

The original license is preserved at `feynman-src/LICENSE`.

SkillForge-specific changes include:

- local SearXNG integration and URL normalization
- unattended deep-research execution through the pipeline sidecar
- regression coverage for the local research workflow
- dependency security updates required by this distribution

See the Git history for the exact patch set.

## Skill prompts

Files under `prompts/skills/` are locally curated or adapted prompt material.
Each imported prompt includes a source label. Before adding another imported
prompt, confirm that its license permits redistribution and record a public,
stable source reference rather than a machine-local path.

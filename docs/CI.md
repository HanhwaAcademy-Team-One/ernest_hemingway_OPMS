# GitHub Actions CI operating guide

This repository currently has **no application code or lockfiles**. These workflows are bootstrap files only; skipped steps are **not** evidence that the application has passed tests.

## Scope

- **CI** ('ci.yml'): on PRs targeting main and pushes to main, evaluate four stable jobs: 'backend', 'gold', 'contracts', and 'web'.
- **Integration** ('integration.yml'): stable 'neo4j' job. Uses Docker-based testcontainers and never touches an operational database. On PRs it runs only when code/ontology/seed/test paths changed; on main pushes it runs if implemented.
- **Eval** ('eval.yml'): only manual dispatch after Step 9. Requires the 'eval' GitHub Environment and its secrets. Uses an isolated Neo4j service. It does not gate merges.
- **Release artifacts** ('release.yml'): only 'v*' tags. Reuses CI and uploads built web and contract files when they exist. **No publishing, AWS, SSH, deployment, or operational DB mutations.**

## Incremental activation

- Python 'backend' activates when 'pyproject.toml' and 'uv.lock' exist. If tests exist without these, it fails. Only tests matching 'test_*.py' are run, excluding marker 'neo4j'.
- 'gold' activates on JSON files in 'data/gold'; 'scripts/check_gold.py' and 'tests/gold' must then exist. pytest uses strict xfail.
- 'contracts' activates on 'contracts/registry_api.schema.json'. The CLI export must reproduce the committed tracked/untracked artifacts.
- 'web' activates on 'web/package.json' and requires 'web/pnpm-lock.yaml' and a pinned 'packageManager'. It regenerates TS types, runs typecheck, lint (if defined), tests and build, and checks that 'mockServer' is not in 'web/dist'.
- 'neo4j' activates when actual integration test Python files exist. PR path filtering is inside the job, **not** the workflow trigger, so required job checks still appear.
- 'eval' has a preflight guard until 'eval/run_eval.py', 'uv.lock', and 'pyproject.toml' exist.

## Branch protection

Once the relevant checks have appeared on a PR, set the following required status checks for 'main':
'backend', 'gold', 'contracts', 'web', 'neo4j'.

Do **not** make 'eval-preflight', 'llm-smoke', or release jobs required. Require pull request review and disallow direct pushes according to team policy. The GitHub UI may show a job qualified by its workflow name; select the names from a real check run.

## GitHub Actions secrets

Only for the **eval** Environment:
- 'OPENAI_API_KEY'
- 'LANGSMITH_API_KEY'
- 'NEO4J_EVAL_PASSWORD'

The 'eval' Environment should require a reviewer for cost-bearing LLM requests. Do not expose these secrets to the CI or integration workflows. Never commit '.env' or DB runtime files.

## Project constraints and follow-ups

- Python 3.12 is read from '.python-version', Node 24 from '.nvmrc', pnpm from 'web/package.json', and installs use only locked dependencies.
- 'astral-sh/setup-uv' is pinned as an action release; pin the uv CLI with a 'required-version' setting during Step 0 to make uv itself reproducible.
- Neo4j '2026.10.1-community' is used in evaluation and provided as 'NEO4J_TEST_IMAGE' for integration tests because this exact image tag is listed in the official Docker image tags. The handoff document instead specifies 2026.10.0; confirm the desired patch and make testcontainers read this variable.
- The PRD v0.3.4 is not yet in this repository. The CLI, scripts, pytest markers, frontend scripts, contract version compatibility and no-network test enforcement depend on implementation. In particular, comparison against previous contract_version examples **is not yet implemented**.
- Test failures (not thresholds for LLM evaluation scores) must block merges after the corresponding phase is implemented.
- No application code, database service or infrastructure provisioning is included in this CI bootstrap.

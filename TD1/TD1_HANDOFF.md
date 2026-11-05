# Ralph — TD-1 handoff

This package supplies proposed Flask/PostgreSQL project scaffolding and CI. It extends the existing TutorDesk repository; it does not replace the group repo or recreate a hosted database.

1. Start from the latest branch containing the team's TD-3/8/9/10 files.
2. Create branch `td1-ralph-foundation`.
3. Extract this package into the **repository root**. It adds root-level app/build/setup files. If README.md, .gitignore, compose.yaml, a devcontainer, or a CI workflow already exists, review and merge their contents instead of overwriting another teammate's work.
4. Include the hidden `.github` and `.devcontainer` folders. On macOS Finder, Command+Shift+period shows hidden files. GitHub's uploader must receive `.github/workflows/ci.yml` at repository root. Uploading just Documents will not install TD-1.
5. Commit and push as Ralph. Suggested message: `TD-1: scaffold Flask app, PostgreSQL setup and CI`.
6. Open Actions and inspect the first actual run. Resolve failures before merging; this handoff does not claim that a run already passed.
7. Open/rebuild a Codespace with this devcontainer and follow README's one-command setup. Time a clean setup and record the result.
8. Provision the actual shared PostgreSQL host and distribute its URL privately. Use the shared-db identity verifier and record all five connection checks.
9. Have each member push their own contribution and record its link; no one can fulfill that acceptance criterion on their behalf.

## Validation performed while preparing this package

- Ten foundation/migration-plan unit tests passed.
- The Python application distribution built successfully, including its HTML template.
- Workflow YAML, Codespaces JSON and shell syntax were checked.
- PostgreSQL-dependent foundation integration test was not run locally (requires a real test server).
- The GitHub Actions workflow, Docker image build, real concurrent tests and clean Codespaces startup remain to be run in the group's repository. Their configured commands are in the workflow and README.

## Important integration choices

- Existing SQL and TD-8/9/10 source files are not included or overwritten.
- Only one of the two incompatible TD-8 migrations is selected. The migration runner records checksums in a separate metadata schema.
- Root compose uses its own dev database volume. An existing untracked schema is never replayed automatically; Ralph must explicitly record only genuinely applied migrations.
- The main app is a starter scaffold with health endpoints. It does not claim finished login, staff permissions or integrated feature screens.
- Shared database provisioning and the five members' actual commits remain external team actions. Keep TD-1 pending until those and the green CI/clean setup evidence are complete.

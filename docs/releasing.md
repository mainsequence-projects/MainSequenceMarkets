# Releasing ms-markets

The PyPI distribution is **`ms-markets`**. Releases follow the same branch-based
process as MetaTables: development pushes publish development builds; merges into
`main` publish stable builds. No manual upload or manually pushed release tag is
needed, and pushing a `v*` tag publishes nothing.

## Branches and versions

| Branch | Purpose | Publication |
| --- | --- | --- |
| Feature branches | Reviewed implementation work, merged into `development` | None |
| `development` | Integration and the next planned release | `X.Y.Z.devN` on each push |
| `main` | Stable releases, through pull requests from `development` | `X.Y.Z` on each merge |

`pyproject.toml` declares the next final version. The development publisher
appends `.devN`, using its GitHub workflow run number. The edit is temporary and
is never committed. PyPI is consulted to refuse used versions, including yanked
releases; it does not select the release number.

Users install a stable release with:

```bash
python -m pip install ms-markets
```

Development releases are selected explicitly:

```bash
python -m pip install --pre ms-markets
```

A development build still resolves the stable `mainsequence-metatable` range
declared in `pyproject.toml`. Pin a MetaTables development build explicitly when
a change depends on one.

## Checks

The reusable `checks.yml` workflow (check name `Package and static checks`)
runs on every pull request and is called by both publishing workflows. It:

- checks that `uv.lock` matches `pyproject.toml` and installs from it
- runs `ruff check` and `mkdocs build --strict`
- runs the full `pytest` suite in parallel (`-n auto --dist worksteal`, see
  [Testing](testing.md#parallel-runs)), which needs no database or platform services
- builds the wheel and sdist, then runs `scripts/check_distribution_sources.py`
  and `twine check --strict`

The distribution check reads the hatch build configuration: the wheel must hold
exactly the files of the declared packages and the force-included
`.agents/skills/ms_markets` bundle, byte for byte, and the sdist must hold every
declared include path. Every top-level package under `src/` must be listed in
`[tool.hatch.build.targets.wheel] packages`.

Run the same checks locally before pushing:

```bash
uv lock --check
uv sync --frozen --all-extras
uv run --frozen --all-extras ruff check --no-fix .
uv run --frozen --all-extras mkdocs build --strict
uv run --frozen --all-extras pytest -q -n auto --dist worksteal
rm -rf dist
uv run --frozen --all-extras python -m build
uv run --frozen --all-extras python -m scripts.check_distribution_sources
uv run --frozen --all-extras python -m twine check --strict dist/*
```

hatchling writes `Metadata-Version: 2.5`, which twine 6 rejects; the `dev` extra
therefore requires `twine>=7`.

## GitHub and PyPI setup

The repository is `MainSequence-Markets/MainSequenceMarkets`. Its GitHub
environments and allowed deployment branches are:

| Environment | Allowed branch | Workflow |
| --- | --- | --- |
| `pypi` | `main` | `publish-to-pypi.yml` |
| `pypi-development` | `development` | `publish-dev-to-pypi.yml` |
| `github-pages` | `main` | `docs.yml` |

The `ms-markets` project on PyPI needs one trusted publisher per publishing
workflow, with owner `MainSequence-Markets` and repository
`MainSequenceMarkets`:

| Workflow | Environment |
| --- | --- |
| `publish-to-pypi.yml` | `pypi` |
| `publish-dev-to-pypi.yml` | `pypi-development` |

Add them in the project's **Manage → Publishing** settings. The workflow
filename and environment must match exactly. Trusted publishing uses GitHub OIDC,
so no long-lived PyPI API token is required.

`main` requires pull requests and the `Package and static checks` check, applies
to administrators, and refuses force pushes and deletion. The repository allows
only merge commits. `development` is not protected: it must share history with
`main` and accept the release workflow's automatic push. A tag ruleset makes
`v*` tags immutable after creation.

## Publishing a stable release

1. Finish changes on `development` and confirm its development build passed and
   installs from PyPI in a fresh environment.
2. On `development`, rename the `## [Unreleased]` section of `CHANGELOG.md` to
   `## [X.Y.Z] - YYYY-MM-DD` for the declared version and start a new empty
   `## [Unreleased]` section above it.
3. Open a pull request from `development` into `main`.
4. Merge it with a **merge commit**. Squashing or rebasing breaks the shared
   branch history needed by the automatic merge back to `development`.

The stable workflow runs the shared checks, refuses an already released version
or a tag on another commit, builds and verifies the package, and uploads it.
After the upload, separate jobs create the `vX.Y.Z` tag and GitHub release,
deploy the documentation, and merge the released commit into `development`. If
`development` still declares the released version, the workflow bumps its patch
number and updates `uv.lock`. That automatic push uses the workflow token and
does not trigger another development publication.

For a minor or major release, declare that version deliberately on `development`
and regenerate the lockfile with `uv lock`. Every merge into `main` is a release:
even a documentation-only change there needs an unpublished version.

## Platform deployment

`.mainsequence/workflows/ms-markets-api.yaml` sets `automatic_deployment: true`
with `tag_regex: null`, so every push to a branch that has a platform release
rebuilds the image, runs the `migrate-markets` Job and redeploys the API. Pushes to
`main` happen only through release merges, so the `main` deployment follows
stable releases.

### Legacy 0017 compatibility

Release 2.2.7 bridges populated PostgreSQL databases at `0017` to `0020` in
place. `0018` and `0019` remain unchanged, and development at either revision
also reaches `0020`. Never reset, downgrade, or stamp a production database to
recover from the retired-history error. See
[the migration guide](knowledge/msm/migrations/index.md) and
[ADR 0046](ADR/0046-legacy-0017-schema-bridge.md).

In addition to the service-free checks, run the original-history regression
against an empty disposable PostgreSQL database on localhost:

```bash
MS_MARKETS_LEGACY_TEST_POSTGRES_URL=postgresql+psycopg2://localhost/markets_migration_test \
  uv run --frozen --all-extras pytest -q tests/msm_migrations/test_legacy_schema_migration.py
```

Confirm the development migration succeeds and its API remains healthy before
merging into `main`. After the Production workflow, verify the Job's preserved
row counts/checksums and successful catalog finalization, the active API revision,
and delegated requests from both static sites to their own environment APIs.
A failed guard blocks rollout; investigate the drift or overlong values instead
of bypassing the check. The bridge's new revisions are forward-only.


Legacy TimescaleDB finalization also requires the shared **MetaTables API
0.1.34** ownership-before-conversion repair. On TimescaleDB 2.10.2, converting
a populated ordinary table and then reassigning it fails when the API login
lacks `CREATE` on `_timescaledb_internal`. The API now transfers the ordinary
table first, then converts it with `migrate_data`, in one transaction. This
requires no new grant or application revision. If `0020` committed but
finalization failed, deploy the repaired shared API and rerun the hosted Job at
head; keep all existing application data and applied revisions. An already
current development hypertable keeps its owner and rows. This is a server
requirement; the Markets migration client requirement is separate (currently 0.1.74).

FastAPI startup also uses `api_endpoint_scope(discovery_timeout=300)` for its
canonical and pricing runtime attachments. Discovery during shared-API wake or
rollout previously exhausted the ordinary 30-second budget. Attachment errors
still fail startup; the scope ends before normal request serving.

Startup retries the gateway’s explicit `503 authentication_unavailable` response
and temporary MetaTables deployment unavailability within one 300-second budget.
Each attempt performs read-only attachment with a fresh endpoint scope. Authentication
`401`, permission `403`, schema errors, and other server failures propagate immediately;
persistent temporary failures also stop startup. Normal requests do not use this retry.

### Upgrading the migration client

The project requires `mainsequence>=9.0.31,<10` and
`mainsequence-metatable>=0.1.74,<0.2`; `uv.lock` and `requirements.txt` select
`mainsequence` 9.0.40 and `mainsequence-metatable` 0.1.74. Move the SDK and the
client together: MetaTables clients before 0.1.51 fail on SDK 9.0.30, and 0.1.60
and later require SDK 9.0.31 or later. The SDK floor also excludes 9.0.25 and 9.0.26,
which raise on the request identity's Teams. After changing the dependency, run
`mainsequence code-repository sync --path .`, refresh the MetaTables-owned guidance
with `metatables copy-metatables-skills --path .`, and run the checks above. Keep the
provider identity, version table, and applied revisions unchanged.

The candidate image uses the shared `upgrade_application()` runner and batched
inspections. The Job explicitly wraps the runner in
`api_endpoint_scope(discovery_timeout=300)` for a waking MetaTables API; ordinary
client discovery defaults to 30 seconds. Check that the Environment's MetaTables
deployment is ready before restarting a workflow that failed during discovery.
The updated runner also sends changed, non-empty authored table and column
metadata during finalization, even without a new Alembic revision. That payload
requires the matching MetaTables API; the updated API also fixes SQLite
multi-batch downgrade finalization. From client 0.1.74 it also sends a time-index
table's cadence when the model's differs from the catalog's, and an API before 0.1.74
refuses that with `422` after the revisions were applied: check the Environment's API
version first when a release changes a `__cadence__`. The Job enables INFO phase
timings and must run even when Alembic is already at head: catalog reconciliation is
not optional. The workflow remains image → migration Job → API deployment, all from the
same candidate image.

Deploy the shared MetaTables API as well to receive its server-side inspection,
unchanged-contract, and startup improvements. A client-only upgrade cannot
change an older deployed API. Verify image preparation, successful migration
finalization, and API rollout separately; a push or an `already current` Alembic
revision alone is not proof of deployment success. See
[Migration diagnostics](knowledge/msm/migrations/index.md#migration-diagnostics-and-repeated-runs).

### Calendar re-sync Job

A stored calendar holds what `pandas-market-calendars` knew when it was written
([ADR 0055](ADR/0055-calendars-as-rules-and-exceptions.md)). A release that upgrades
the library does not change any stored calendar: no step of the workflow runs
`resync-calendars`, it has no schedule, and the Markets API never writes a calendar
again by itself. A person runs the Job when they want the calendars to take what the
library in the deployed image knows:

```bash
mainsequence code-repository jobs list
mainsequence code-repository jobs run <JOB_UID> --arg=--dry-run
mainsequence code-repository jobs run <JOB_UID>
mainsequence code-repository jobs run <JOB_UID> --arg=NYSE --arg=CustomNYSE
mainsequence code-repository jobs runs logs <JOB_RUN_UID> --max-wait-seconds 900
```

- Without a name the Job takes every calendar the adapter wrote. With names it takes
  those.
- `--dry-run` prints the same report and writes nothing. Run it first: the report
  lists, per calendar, the library version before and after, the range, and the
  exceptions it would add and remove.
- Every `user` exception is kept.
- The Job exits with 1 when a calendar fails. The calendars before it are written and
  the ones after it are still tried.

Run it once after the release that carries revision 0027. That revision converts each
stored calendar from its own rows, so a calendar still ends where its rows ended and
keeps the hours it had stored. The Job takes it to the library's range, 1990-01-01 to
2200-12-31 for most calendars, and to the library's hours. Read the dry run before
writing: a calendar whose stored hours differ from the library's changes its sessions,
and with them the rebalance times of the portfolios on it.

### MetaTables access in each Environment

The `migrate-markets` Job, the `markets-api` release and the `resync-calendars` Job run
as their own workload Users. The workflow gives them the `reader` policy on the
MetaTables branch (`access.branches`), so they can find the Environment's MetaTables
API. Their access to the ms-markets tables is a MetaTables role on the
`mainsequence.markets` namespace (MetaTables ADR 0024). A role on the namespace covers
every table in it, including tables registered later.

The role comes from this repository's branch, not from each workload User (MetaTables
ADR 0029). The migration provider declares it (`BRANCH_ACCESS` in `msm_migrations`):

```python
BRANCH_ACCESS = {markets_namespace(): "editor"}
```

After each finalization the `migrate-markets` Job writes that binding for its own
branch. Every workload declared on the branch then has `editor` on its first request,
also a Job or release the platform recreated or renamed, and nobody grants anything.
An Environment is bound to one git branch, so the binding never reaches another
Environment's workloads.

| Principal | Role on `mainsequence.markets` | How |
| --- | --- | --- |
| this repository's branch: `migrate-markets`, `markets-api`, `resync-calendars` | `editor` | declared by the migration |
| a person, or a Team of people only | `owner` | granted by a person; a workload is never an owner |

A branch holds one role per namespace, so the API and `resync-calendars` hold `editor`
like the Job, which also allows changing and deleting the namespace's tables. Neither
does: the API's routes and the calendar Job only read and write rows.

The Job can declare only a role it holds itself, so it needs `editor` before its first
declaration:

- **In a new Environment** nobody acts. The first `migrate-markets` run registers the
  tables, which creates `mainsequence.markets` and grants the Job `editor`; the same run
  then declares the branch. The people who manage the Job manage the namespace's
  access: they grant `owner` to themselves or to a Team they belong to, so the
  namespace keeps an owner.
- **Where the namespace already exists** and the branch has no binding yet, an owner or
  an Organization admin grants the branch `editor` once, by its UID, in that
  Environment's MetaTables Admin or with
  `grant_role(branch_uid, "editor", principal_kind="branch")`. `mainsequence.markets`
  predates roles in the development and Production Environments, so both need this one
  grant. Do not grant the Job's workload User instead: that binding is lost when the
  platform recreates the Job.

Without `editor`, the Job's registration fails with `403` `namespace_access_required`
(`table_not_editable` for an existing table), naming its workload User as
`caller_user_uid`; the API rollout is blocked and the previous release keeps serving.
A declaration the API refuses fails the Job with `BranchAccessRefused` after the
migration itself is applied. Both succeed on the next run after the grant.

The `resync-calendars` Job is not part of a rollout. Without its role, a run of it
fails and nothing else is affected.

**Consumers.** An application that uses the ms-markets tables gets its roles in each
Environment from an owner of `mainsequence.markets`, who grants them to the
application's code repository branch
(`grant_role(branch_uid, role, principal_kind="branch")`), never to its workload Users
or to a Team that contains them. Teams are for people and branches are for workloads:
a recreated workload gets a new User, and its branch stays the same. A branch holds one
role per namespace or table, the strongest its workloads need:

| Consumer workload | Role |
| --- | --- |
| Producer that publishes signal weights, portfolio weights or portfolio values through the Markets API (`msm.client`, remote backend) | none on `mainsequence.markets`; it needs only access to the Markets API |
| Migration Job that registers tables in `mainsequence.markets` | `editor` on the namespace |
| Updater producer that writes an ms-markets table directly | table `editor` on each output table, plus `data_viewer` on the namespace |
| Row writer (assets, OpenFIGI details, categories, calendars, Index rows) | `data_writer` on the namespace |
| Reader | `data_viewer` on the namespace |

The grants go one way. Markets workloads (`migrate-markets`, `markets-api`,
`resync-calendars`) never get a role on an application's namespace or tables:
Markets reads and writes only its own tables
([ADR 0060](ADR/0060-producers-publish-markets-reads-only-its-own-tables.md)), so
a new Environment needs no person's step for Markets to read a producer.

Prefer table `editor` for producers: namespace `editor` would also let them delete
every table in the namespace. Grant before the consumer's push when its workload
already exists. A workload the push creates gets its role right after it; if it
attaches ms-markets tables at startup (`msm.start_engine`), its first rollout fails
until then and the next push deploys it. A consumer keeps its own tables in its own
namespace, which its first migration creates.

## Failure recovery

Before upload, failed checks publish nothing. Correct the problem on
`development` and push again. The development publisher can also be dispatched
manually from `development`; each new run gets a new serial. Dispatching it from
another branch publishes nothing.

PyPI accepts each distribution filename once. Do not rerun a complete stable
publication after its upload succeeded. If tagging, documentation, or the
next-version job failed afterward, rerun only the failed jobs in the same run.
If an upload only partially succeeded, inspect PyPI's uploaded files before
retrying; do not replace existing files or assume a new build is identical.

Resolve a merge-back conflict on `development` while preserving both branch
histories and the intended next version, then regenerate the lockfile and run the
checks. The documentation workflow can be dispatched from `main` to recover its
deployment independently.

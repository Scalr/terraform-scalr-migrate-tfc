# Changelog

All notable changes to this project will be documented in this file.

## [Unreleased]

### Added

- `--scalr-workspace-name`: set the name of the migrated workspace in Scalr. See [Renaming a workspace](README.md#renaming-a-workspace).

### Changed

- README: migrating provider configurations and workspaces is now described as two steps. Run
  `create-provider-configurations.sh` first, then `migrate.sh`.
- README: added a section on how sensitive environment variables are migrated.

### Fixed

- `migrate.sh` no longer prints the Scalr and TFC/E tokens to the console. Replace tokens that may have ended up in CI
  or debug logs.
- `--migrate-variable-sets-only` no longer crashes when it links a variable set to a workspace.
- Provider configurations are now linked to workspaces that already exist in Scalr, not only to new ones.
- Migration no longer hangs at `terraform init` in workspaces with many providers or modules.
- Sensitive environment variables were silently skipped when the TFC variable set with the Scalr credentials was not
  global. The migrator now applies the set to the workspace, and warns if the set is missing or incomplete.
- A TFC working directory with a leading slash (`/terraform/dev`) no longer makes the migrator run from the filesystem
  root.
- Migrating state into a workspace with the version `auto` or `latest` no longer fails with `Invalid version`.
- An existing workspace with an older version than its state is now upgraded; the upgrade request was incorrect.
- Workspaces and variables deleted and recreated in Scalr no longer break the post-migration apply with "already in
  use".
- Existing workspaces with the same variable name no longer produce duplicate resources in the generated code.
- An outdated Scalr token in `~/.terraform.d/credentials.tfrc.json` is now replaced instead of failing the
  post-migration steps with `unauthorized`.

## [0.6.0]

Migrate in waves: choose the workspaces, preview the run, migrate, and verify the result. See
[Migrating in waves](README.md#migrating-in-waves).

### Added

- `--inventory`: export workspaces, team access, state consumers and run triggers to CSV, or to TSV with
  `--inventory-format tsv`.
- `--workspaces-file`: migrate the workspaces listed in a file.
- `--dry-run`: preview a migration and its blockers without changing anything.
- `--verify`: compare migrated workspaces with TFC/E. `--verify-plan` also starts a plan in each VCS-driven workspace.
- `--team-map` and `--team-access`: migrate team access to Scalr access policies.
- `--workspace-defaults`: set Scalr-only workspace settings, such as SSH keys and run timeouts.
- `--layout per-workspace`: generate a separate `.tf` file for each workspace.
- Run triggers are migrated. Use `--skip-run-triggers` to disable this.
- Every run writes a JSON report. Use `--report-file` to change its location.
- `workspace-map.json` records which Scalr workspace each TFC/E workspace was migrated to.

### Changed

- **Exit code:** the migrator exits with code 2, not 0, when only some workspaces fail.
- **Sensitive variables** are no longer written to the generated code, where their values were in plain text. They are
  still created in Scalr.
- **Provider version:** the generated code requires `scalr/scalr` 3.20.0 or later, and uses
  `scalr_workspace_remote_state_consumer` instead of the deprecated `remote_state_consumers` attribute.
- The generated code now includes variable sets.
- `imports.tf` keeps the imports of earlier runs, so several waves can be applied together.
- Remote state consumers can be migrated in a later wave than the workspace they read from.
- Reruns no longer start a TFC/E run for sensitive environment variables that already exist in Scalr.
- Empty working directories and descriptions no longer show up as changes in the first plan.

### Fixed

- `migrate.sh` no longer reports success when the migration failed.
- HCL variables and values with quotes, backslashes or `${` no longer produce invalid generated code.
- Variables of workspaces that already existed in Scalr no longer reference a missing data source in the generated code.
- Recovering sensitive Terraform variables no longer fails when a value comes from a variable set or a default.
- Sensitive environment variables are reported as unrecovered when `terraform init` fails; the plan is not started.
- An error in migrating remote state consumers no longer stops the whole run.
- Failed workspaces are no longer also listed as skipped.

## [0.5.0] - 2026-09-23

Create Scalr provider configurations from the cloud credentials stored in TFC/E. See
[Creating provider configurations](README.md#creating-provider-configurations).

### Added

- `create-provider-configurations.sh`: creates one Scalr provider configuration per AWS, Azure, or Google Cloud account,
  and writes a map of which workspace uses which one.
  - Sensitive credentials are copied inside a TFC run and never reach your machine.
  - Names and settings come from a parameters file or `--name-template`.
  - Existing provider configurations are reused, unless `--update-existing` is set.
  - New provider configurations are not shared: each environment is given access explicitly or by the migration.
  - Workspaces with dynamic (OIDC) credentials are reported and skipped.
- `--pc-map`: `migrate.sh` reads the map and links each workspace to its provider configuration, so one run can cover
  several cloud accounts.
- `--skip-provider-credentials`: do not copy credentials that a provider configuration already holds.
- `--apply-auto-approve`: run the post-migration apply without a confirmation prompt.

### Changed

- API errors now name the invalid field and show up to three errors.

### Fixed

- A second migration into the same directory no longer generates invalid or duplicate Terraform code.
- `--pc-name` with an unknown name now reports "not found" instead of failing with `IndexError`, and only matches the
  exact name.

## [0.4.4] - 2026-08-14

### Added

- `--management-workspace-name`: set the name of the management workspace.
- `--migrate-variable-sets-only`: migrate only variable sets, without workspaces, state, or workspace variables.

### Fixed

- Sensitive environment variables: older configuration versions are tried when the latest one cannot be downloaded
  (`KeyError: 'download'`).
- Workspaces without a working directory no longer fail with `TypeError`.
- A failure to recover sensitive variable set values no longer stops the rest of the variable set from being migrated.
- Corrected the help text of `--credentials-set-name`.

### Removed

- Leftovers of the `--skip-workspace-creation` flag, which was removed in 0.4.3.

## [0.4.3] - 2026-06-04

### Added

- `--opentofu-version` flag to pin the OpenTofu version used when `--use-opentofu` is enabled (default: latest active
  OpenTofu in Scalr; must be >= 1.6.0).
- `--credentials-set-name` flag to customize the TFC variable set name used for migrator backend credentials during
  sensitive environment variable migration (default: `Scalr-Creds`). That set is still excluded from variable set
  migration to Scalr.

### Removed

- `--skip-workspace-creation` flag and related startup validation in `migrate.sh`.

### Changed

- `--vcs-name` is no longer required at CLI startup; it is required when the migration encounters VCS-driven workspaces.
- OpenTofu migration threshold documented as Terraform >= 1.6.0 (was described as > 1.5.7).
- Migrator credentials variable set name is configurable via `--credentials-set-name` instead of a hardcoded constant (
  `TFC_MIGRATOR_DEFAULT_SECRETS_VARSET_NAME`).

### Breaking Changes

- `--skip-workspace-creation` has been removed. Workspaces are always created if they don't exist in Scalr prior to the
  migration.

## [0.4.2] - 2026-06-03

### Added

- Added `--skip-variable-sets` flag to skip TFC variable set migration while still migrating workspace-level variables.

### Changed

- Post-migration steps (`fmt`, `init`, `apply`) use OpenTofu (`tofu`) when `--use-opentofu` is enabled instead of the
  Terraform CLI.
- Updated README with authentication parameter precedence, `--skip-variable-sets`, and OpenTofu post-migration behavior.

### Fixed

- Command-line arguments and environment variables now take precedence over tokens read from
  `~/.terraform.d/credentials.tfrc.json`.
- Inline `--pc-name=` and `--agent-pool-name=` arguments in `migrate.sh` now map to the correct environment variables.

## [0.4.0] - 2026-05-14

### Added

- Added support for TFC variable set migration to Scalr.
- Added migration of variable set workspace links and environment access updates.
- Added support for sensitive variable set value recovery from plans and TFC runtime environment.

### Changed

- Variable set migration only processes TFC sets that are global, attached to the filtered `--tfc-project`, or attached
  to at least one workspace migrated in this run.
- TFC-global variable sets use Scalr `is-shared` with no explicit environment relationships; non-global sets use
  explicit environment access merged on reruns when a matching set already exists by name.

### Fixed

- Fixed `none is not an allowed value` (HTTP 422) error when creating a workspace whose `auto-apply`, `operations`, or
  `speculative-enabled` attribute is inherited from TFC organization defaults. The migrator now falls back to TFC's
  documented defaults (`auto-apply=false`, `operations=true`, `speculative-enabled=true`) when these fields are null.

## [0.3.6] - 2026-01-14

### Added

- Added support for migration of sensitive environment variables.

### Changed

- Improved reading of sensitive Terraform variables if the current workspace run did not produce any plan file.

## [0.3.5] - 2025-11-06

### Added

- Cross-platform compatibility for Windows and Linux/macOS systems
- Support for Git Bash, WSL, Cygwin, MSYS2 on Windows and native bash on Unix-like systems
- `--skip-post-migration` option to skip automatic Terraform steps (fmt, init, apply)
- Automatic Python 3.x detection (tries python3.12, python3, python in order)
- Cross-platform virtual environment activation handling
- Graceful handling when `jq` is not available for credential parsing
- Automatic TFC agent pool to Scalr agent pool mapping by name during workspace migration

### Changed

- Enhanced workspace pattern matching with better wildcard support and error handling
- Improved home directory detection for cross-platform credential file access
- More robust command existence checking across different platforms
- Better error messages and fallback behavior for invalid regex patterns
- Agent pool assignment logic now prioritizes TFC workspace-specific agent pools over global configuration

### Fixed

- Regex error "nothing to repeat at position 0" in workspace pattern matching
- Cross-platform path handling for generated Terraform directories
- Virtual environment activation paths for Windows vs Unix systems
- Pattern matching now properly handles shell wildcards (`*`, `?`) and escapes special regex characters

### Technical Improvements

- Added platform detection for Windows (Cygwin, MinGW, MSYS) vs Unix-like systems
- Enhanced pattern cleaning and validation in workspace filtering
- Improved error handling with try-catch blocks and fallback mechanisms
- All shellcheck linting warnings resolved

## [0.3.4] - 2025-04-17

### Bug Fixes

- Processing of shell parameters and handling of missing provider configuration

## [0.3.3] - 2025-04-17

### Enhancements

- Support for agent pool linking via `--agent-pool-name` argument
- Automatic updated of the provider configuration environment access of newly created environments

## [0.3.2] - 2025-04-16

### New Features

- Support for provider configuration linking via `--pc-name` argument
- Improved variable handling with pattern-based skipping

### Improvements

- Updated workspace creation to support provider configuration linking

### Fixes

- Setting workspaces working directories

## [0.3.1] - 2025-04-14

### Changes

- Added proper handling of multiline trigger patterns using heredoc (EOT) format
- Enhanced workspace configuration handling with improved trigger pattern validation

## [0.3.0] - 2025-04-11

### Features

- Terraform code generation of migrated environment, workspaces, and variables.
- Added support for TFC projects to filter workspaces during migration
- Improved virtual environment handling with dependency installation only on first run
- Enhanced credential management with support for `~/.terraform.d/credentials.tfrc.json`
- Improved console output with color-coded messages and clear section headers

### Breaking Changes

- Renamed TFC-related arguments for consistency:
    - `--tf-hostname` → `--tfc-hostname`
    - `--tf-token` → `--tfc-token`
    - `--tf-organization` → `--tfc-organization`
- Renamed lock-related argument:
    - `--lock` → `--skip-tfc-lock`
- Removed `--account-id` requirement as it's no longer needed
- Improved help text with better descriptions and formatting

### Default Values

- `TFC_HOSTNAME` defaults to "app.terraform.io" if not specified
- `SCALR_ENVIRONMENT` defaults to `TFC_PROJECT` or `TFC_ORGANIZATION` if not specified
- `MANAGEMENT_ENV_NAME` defaults to "scalr-admin" if not specified

### Dependencies

- Requires Python 3.12 or higher
- Dependencies are now installed only once when the virtual environment is first created
- Subsequent runs will reuse the existing virtual environment

### Post-Migration Steps

- Automatically navigates to the generated Terraform directory
- Runs `terraform init` and `terraform apply` to complete the migration

### Example Usage

```bash
./migrate.sh \
  --scalr-hostname account.scalr.io \
  --scalr-token your-token \
  --tfc-hostname app.terraform.io \
  --tfc-token your-token \
  --tfc-organization your-org \
  --tfc-project your-project \
  --vcs-name your-vcs
```

### Stability Improvements

- Fixed dependency installation to only occur on first run
- Fixed credential file reading to properly handle missing values
- Improved error handling for missing required parameters
- Fixed environment variable handling and default value assignment

[0.6.0]: https://github.com/your-org/terraform-scalr-migrate-tfc/releases/tag/v0.6.0
[0.5.0]: https://github.com/your-org/terraform-scalr-migrate-tfc/releases/tag/v0.5.0
[0.4.4]: https://github.com/your-org/terraform-scalr-migrate-tfc/releases/tag/v0.4.4
[0.4.3]: https://github.com/your-org/terraform-scalr-migrate-tfc/releases/tag/v0.4.3
[0.4.2]: https://github.com/your-org/terraform-scalr-migrate-tfc/releases/tag/v0.4.2
[0.4.0]: https://github.com/your-org/terraform-scalr-migrate-tfc/releases/tag/v0.4.0
[0.3.6]: https://github.com/your-org/terraform-scalr-migrate-tfc/releases/tag/v0.3.6
[0.3.5]: https://github.com/your-org/terraform-scalr-migrate-tfc/releases/tag/v0.3.5
[0.3.4]: https://github.com/your-org/terraform-scalr-migrate-tfc/releases/tag/v0.3.4
[0.3.3]: https://github.com/your-org/terraform-scalr-migrate-tfc/releases/tag/v0.3.3
[0.3.2]: https://github.com/your-org/terraform-scalr-migrate-tfc/releases/tag/v0.3.2
[0.3.1]: https://github.com/your-org/terraform-scalr-migrate-tfc/releases/tag/v0.3.1
[0.3.0]: https://github.com/your-org/terraform-scalr-migrate-tfc/releases/tag/v0.3.0

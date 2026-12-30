# Trevor's macOS mise setup

Reproducible host setup for an Apple Silicon Mac. This repository is the live global mise configuration at `~/.config/mise`. Development projects continue to use their devcontainers.

`config.toml` declares the global tools, four native command-line packages, 23 desktop app casks, Poppins, MarkText, PyMOL, Backplane, shell repositories, managed shell files, Google variable fonts, and automatic update jobs. Native packages use mise's built-in `brew` and `brew-cask` backends; a Homebrew installation or executable is not required. Native libraries are resolved automatically. Claude Code is the global `claude` tool from Mise’s registry; it does not depend on a global npm installation. Its background updater is disabled in the Mise environment so Mise handles updates. The terminal command `codex` comes from the global Mise registry tool `codex@latest` and follows the same 24-hour release-age policy. Run `mise which codex` to locate the standalone CLI. The desktop app maintains its own bundled binary. Claude Desktop and T3 Code Nightly retain their built-in app updaters and can be adopted without replacing their installed bundles. Blender is installed and upgraded through Mise’s native cask backend. Its release downloads use Blender’s official mirror service and retain the cask’s checksum verification.

[Backplane](https://github.com/BackplaneWorks/Backplane) is available in `~/Applications/Backplane.app`, or from the terminal with `backplane` and `backplane-app`. Its first launch handles agent selection, telemetry preferences and Backplane KiCad setup. No CAD projects, accounts or hub data are part of this repo.

On a fresh Apple Silicon Mac, the final bootstrap hook installs the latest stable Backplane release at least 24 hours old. It verifies the [publisher’s signed manifest](https://github.com/BackplaneWorks/Backplane/blob/v0.17.3/docs/deploy.md) against a pinned Ed25519 key, then checks the native archive size, SHA-256, app identity, commit and code signatures. The Mac launcher is ad-hoc signed. This setup leaves Gatekeeper settings unchanged.

Both maintenance modes check the active version in `~/.local/share/backplane/CURRENT`. Updates also install a missing copy. Once installed, Backplane’s own updater handles switching builds and rollback while the hub is running. Its schedule is independent of Mise’s 24-hour hold. Open Backplane to pick up a pending release. A conflicting command or incomplete installation requires review before bootstrap can proceed.

Google Antigravity is available from Applications and the terminal. Launch the desktop app with `open -a Antigravity` or run `agy` for the standalone CLI. Mise manages the desktop cask and updates the CLI under the global 24-hour release-age policy.

## Restore on a new Mac

Install the official Mise binary, then let Mise install Apple’s Command Line Tools if needed. This step comes before Git is needed to clone the repository. It can request administrator authorization. Bootstrap also declares `command_line_tools = true` to check the prerequisite on future restores.

```sh
curl -fsSL https://mise.run | sh
"$HOME/.local/bin/mise" -C "$HOME" bootstrap macos command-line-tools apply -y
"$HOME/.local/bin/mise" -C "$HOME" bootstrap --adopt 'https://github.com/trevordcampbell/mise-setup.git?ref=verified' --yes --force-dotfiles
exec zsh -l
```

`--adopt` clones the repository into `~/.config/mise`, so later commands read it as their global configuration. `--force-dotfiles` replaces existing shell startup files with this setup; review those files first when restoring onto a Mac with custom settings. An existing nonempty `~/.config/mise` that is not this repository must be reviewed and merged or moved aside before adoption. On an already adopted Mac, pull and reconcile the complete setup with `mise run setup:sync`. Local Git edits are preserved and reported, and missing native packages are installed before upgrades. You can also preview with `mise -C "$HOME" bootstrap --dry-run`; apply with `mise -C "$HOME" bootstrap --yes --skip-dirty`. Add `--update` to fast-forward the configuration checkout first.

Mise must live at `~/.local/bin/mise`, because the update jobs use that stable path. Initial native package setup may ask for administrator authentication to create `/opt/homebrew`. Use Mise 2026.12.20 or later. The font glob and tool watcher declare `requires_tools`. The post-tools hook stages fonts and configures the stable GitHub helper only when needed. The separate RunAtLoad job needs Python early on fresh machines. The final hook installs MarkText and PyMOL and generates shell completions.

This manifest targets macOS ARM64, not a Linux server or Intel Mac. App logins, licenses, preferences, terminal font selection, documents, OrbStack containers, and application databases still need their own restore or sign-in. App Store applications, licensed vendor applications, and macOS system applications are outside this manifest. No project configurations, APFS volumes, or Time Machine settings are changed.

Node and Python use Mise’s latest eligible runtimes with their upstream bundled npm and pip. The disposable restore test checks the active binaries and runs both package managers, then repeats installation to verify that nothing changes.

## Python and uv

Mise manages the current Python interpreter and `uv@latest`; both join automatic tool updates. Pyenv is not installed. `UV_PYTHON_PREFERENCE=system` makes uv prefer Python already supplied by Mise. A project that explicitly requires another Python version can still ask uv to download it when needed.

Use `uv venv` to create an environment, `uv pip install` for packages inside it, `uv sync` / `uv run` for projects already configured for uv, and `uvx` for temporary Python command-line tools. Existing development projects and devcontainers are not converted automatically. For a new environment using the current host Python explicitly, run `uv venv --python "$(mise which python)"`.

The optional terminal tools `cmatrix`, GNU `gzip`, `tree`, and `wget`, the disabled `fzf-tab` checkout, and the Supabase CLI are intentionally excluded. macOS supplies `gzip`, `gunzip`, and `curl`.

Reference: [uv Python discovery and preferences](https://docs.astral.sh/uv/concepts/python-versions/).

## Editor setup for development containers

Mise merges the single `dotfiles.repository` key from [devcontainers.json](dotfiles/devcontainers.json) into the Grok Build and VS Code user profiles. Grok Build uses the historical profile directory on disk. Both editors point to [dotfiles-devcontainer](https://github.com/trevordcampbell/dotfiles-devcontainer). JSONC merging preserves unrelated preferences and comments. Keep whole editor profiles, synced state and tokens outside this repository.

The setting selects the repository for future container setup. It does not switch an existing container's checkout, start a container, or change volumes. The Mac can check both profile settings with `mise dotfiles status`.

## Shell setup

Open a new terminal after a shell update. Run `mise run shell:doctor` to test the installed links, login shims, interactive Mise activation, completions, PATH, aliases and fzf bindings. It queues input before the first prompt in real login and non-login terminals. Both maintenance modes and the scheduled update run the shorter startup checks. `mise run shell:update` runs the full doctor after refreshing repositories and completions.

Zsh shares the native package and OrbStack paths through `dotfiles/paths.zsh`. Oh My Zsh loads MarkText, interactive directory completion, autosuggestions and syntax highlighting. The latter two are the only external plugins. Mise owns repository updates. Powerlevel10k keeps instant prompt diagnostics enabled and shows cloud and Kubernetes context on relevant commands.

Mise installs [Worktrunk](https://worktrunk.dev/) as `worktrunk@latest` under the global release-age policy. In interactive Zsh, `wt list` shows the worktrees and `wt switch <branch>` changes the current shell’s directory. The managed Zsh file loads Worktrunk’s wrapper and completions. Keep project paths and preferences in the local `~/.config/worktrunk/config.toml` file.

Bash and Zsh use the installed fzf integration. In Zsh, Ctrl-R searches history, Alt-C opens the directory picker and Tab retains interactive directory completion. Git and Docker completions come from Git and OrbStack. Use the full Git and Docker commands in place of the old plugin shortcuts.

| Shortcut | With eza | Native fallback |
| --- | --- | --- |
| `l` | Respect Git ignores | Standard listing |
| `la` | Include hidden files | Include hidden files |
| `ll` / `lla` | Long listing / include hidden files | Long listing / include hidden files |
| `lt` / `lta` | Tree / include hidden files | Recursive listing / include hidden files |

Use `command ls` for macOS-specific flags. The [devcontainer dotfiles](https://github.com/trevordcampbell/dotfiles-devcontainer) follow this shortcut layout and keep the image's own tools. Containers handle Bun's Node compatibility link locally. Neither repository downloads the other at shell startup.


Official references: [install mise](https://mise.jdx.dev/installing-mise.html), [bootstrap](https://mise.jdx.dev/bootstrap.html), and [adopt a global configuration repository](https://mise.jdx.dev/bootstrap/from-repository.html).

## Automatic updates

Mise enforces the documented minimum through `min_version`. Verification checks it against the oldest tested CI job and these instructions. To upgrade an older installation, use `mise self-update` first.

Report tasks work even when a global tool is missing. The global setting `task.run_auto_install = false` stops pre-task installs for all tasks on this Mac. A project that needs this behavior can opt in with `MISE_TASK_RUN_AUTO_INSTALL=1 mise run TASK`. Maintenance also disables automatic installs inside preview and reporting commands. They can refresh metadata, logs and reports. Normal updates, explicit installs and bootstrap still provision tools. The wrapper needs a working Mise Python to start.

Only redundant scheduled triggers can reuse a successful full run from the last five minutes. The daily sweep at 03:00, weekly cleanup when due, manual commands and failed runs still get a fresh pass. Reuse requires the same verified revision and setup signature, matching inventory, complete audits, healthy launchers, no new eligible tool or Mise upgrade, and all deferred apps still open. Unknown results trigger a full pass. A reuse is recorded separately in `last-coalesced.json` and never advances the scheduled success timestamp.

The built-in tool watcher checks Mise first with `tool_update.self_update_first`. Nightly maintenance checks the eligible version and global outdated list. If the watcher has already updated the machine, the nightly job skips duplicate upgrades. A failed or inconclusive lookup falls back to normal upgrades. Manual updates explicitly request both upgrades. A failed Mise self-update blocks tool upgrades and tool-installing bootstrap steps in that run. The full run still checks advisories.

Maintenance overlaps up to five vendor metadata requests with the security checks. Version and dependency scans run concurrently with independent logs. The dependency stage records the actual scanner duration in `scan_seconds`. Its visible elapsed time includes only the remaining wait. Font family metadata is queried in parallel before sequential verification and deployment. A result older than five minutes is refreshed. Installs, app usage checks and disk image mounts remain sequential. Zoom, OrbStack and Spotify keep their dedicated checks. Completion generation depends on the installed Mise and Codex binaries, configuration and actual output files. Font staging checks the eligible upstream revisions and verifies the local fonts and licenses before reusing an index.

The maintenance LaunchAgent runs at login/load and daily at 03:00. It updates mise, global tools, rustup, native packages, idle desktop apps, fonts, and clean shell repositories, including this configuration checkout. Running applications wait for a later run. Repository updates only fast-forward and skip local edits. Mise, tool, MarkText, and PyMOL releases observe a 24-hour minimum age; rustup uses its official stable self-updater. Oh My Zsh's separate updater is disabled.

MarkText resolves the latest eligible stable ARM64 release from its official GitHub releases, enforcing the 24-hour release age, exact download path, and SHA-256 digest. The bootstrap final hook runs the same resolver, including when MarkText is missing on a new Mac. Mise applies its verified artifact from an isolated generated config in `~/.local/state/mise/maintenance/marktext/`, and codesign plus the installed version are checked after installation. `release.json` records verified success. No release fields or generated state are written into the Git checkout. API errors or missing digests fail visibly; they never fall back to an unverified download.

PyMOL uses Schrödinger’s licensed Apple Silicon app. Bootstrap and daily maintenance resolve the official ARM64 disk image after the 24-hour release hold. Maintenance verifies the app’s version, architecture, Developer ID, and Gatekeeper assessment, then passes the verified image’s SHA-256 to Mise’s native `macos-app:pymol` installer. The generated declaration lives under `~/.local/state/mise/maintenance/pymol/`. Updates wait while PyMOL is open. A new Mac needs a current Schrödinger License Manager (SLM) license. Keep the license outside the public bootstrap. [PyMOL activation instructions](https://pymol.org/support.html) Mise can adopt an identical native bundle. An existing unmanaged Intel installation needs a one-time replacement.

Poppins installs all 18 static styles. Open Sans, Rubik, and Space Grotesk use all variable TTF styles supplied upstream, including italics where available. The font helper downloads from immutable official `google/fonts` revisions, verifies Git blob hashes, keeps OFL licenses locally, and avoids full repository clones. Font sources, caches, receipts, and update logs are regenerated on each machine.

```sh
mise run maintenance:check
mise run maintenance:update
mise run maintenance:status
mise run setup:sync
mise run maintenance:health
mise run maintenance:history
mise run maintenance:dependencies
mise run shell:status
mise run shell:doctor
mise run shell:update
mise run fonts:check
mise run fonts:update
```

### Find installed software

The private `app-observations.json` keeps one result per app. Checking a different target leaves earlier failures visible until a fresh check succeeds or the evidence expires. Inventory checks local process state again for pending updates. Once an app closes, the list can show **Ready to update** without another network call. The detailed view includes the local check time. The installer always checks again before applying an update.

Use `mise run maintenance:list` for the Mac inventory. The native `mise list`, `mise ls` and shell integration keep their standard behavior. The right column gives the name to use with the maintenance commands.

```sh
mise run maintenance:list
mise run maintenance:list grok backplane
mise run maintenance:list rust --verbose
mise run maintenance:list --interactive
mise run maintenance:list --all
mise run maintenance:list --json
```

Search by name, category, version, project or ID. In the interactive view, type to filter, press Enter to browse with the arrow keys, Ctrl+F to search again and Esc to exit. The browser reads one local snapshot and never starts an update. Plain terminals and pipes get text. JSON includes all groups by default, plus counts and read errors. The report may contain local project names. Keep it private.

The default groups include apps, CLI tools, directly requested native commands, managers, font families and retained versions. `--all` also shows linked packages, individual fonts, repositories, completions, deployment rules and configured jobs. Use `maintenance:health` for live service checks. Only rows with an update name can be targeted. Full maintenance handles the setup, repositories and variable fonts together.

The app column shows the live version. A [self-updating app](https://mise.jdx.dev/bootstrap/packages/brew-cask.html#self-updating-apps) can move ahead of its original Mise receipt. Healthy differences stay out of the compact view. The list highlights available updates, deferrals, missing evidence and ownership problems. A receipt ahead of the app needs review.

- Run `mise run maintenance:list grok-build --verbose` or select an app in `--interactive` to compare its installed version, receipt, cask and update channel. JSON includes `receipt` and `app_status` on supported cask apps. The native `mise list` command is unchanged.
- Inventory reads local data only. It uses Mise’s cached cask catalogue and the latest full or targeted check for each app. Observations expire after 36 hours. A failed check or a change to the installed version invalidates earlier vendor evidence. Run `mise run maintenance:check` to refresh it. CodexBar uses the declared publisher tap, OrbStack uses its own update check and Zoom uses the cask as its release channel.
- `maintenance:health` checks the receipt, app location, bundle identifier and registered command launchers. Previews report problems without repairing them. Scheduled and manual updates can restore a missing external launcher when Mise’s schema 3 receipt, link fingerprint, executable and bundle agree. Existing files and redirected links are left alone. Conflicts and ambiguous receipts require review. Explicitly configured first-time adoption still goes through Mise.

Maintenance never rewrites receipts or reinstalls an app just to align version numbers. Normal upgrades continue to use the existing installers and running-app guards.

Retained Rust rows identify direct toolchain pins in top-level projects under `~/code`, `~/Developer`, `~/Projects` and `~/src`. Values marked ≈ use the last cleanup's size measurement. `--verbose` measures sizes again and runs the broader read-only Rust policy check. Cleanup still verifies its full set of safeguards before removal. For other tools, the queued time is the earliest removal time, subject to active processes.

### Update selected items

```sh
mise run maintenance:check grok-build backplane
mise run maintenance:update grok-build
mise run maintenance:check --early agy grok-build
mise run maintenance:update --early agy grok-build
mise run maintenance:inspect --source targeted
```

Tab completion uses the installed manifest. Names, quoted display names, exact IDs and unique prefixes work. `grok` selects Grok Build, `t3` selects T3 Code Nightly, `claude` selects Claude Code and `claude-desktop` selects Claude Desktop. A typo or ambiguous name stops the entire selection before installation. Local package exclusions apply.

`--early` requires explicit targets. It relaxes release age only for those selections and that invocation. Mise tools use a zero minimum release age. MarkText, PyMOL and Backplane use their normal release channels without the 24-hour hold. Package managers and self-updaters may have independent policies. Running-app deferrals, channel checks, integrity checks, Zoom authorization and Backplane’s own update guard still apply. The scheduled policy stays at 24 hours.

Targeted checks and updates use the maintenance lock and the same app installers as full maintenance. Required native dependencies may change along with a requested package. These runs skip unrelated setup, cleanup and security scans and write `last-targeted.json` separately. They leave the full update, preview and audit reports intact. Run the full command without names for normal maintenance.

For MarkText and PyMOL, the wrapper validates each generated package-only manifest and lets Mise record its empty tool requirements offline. It uses a disposable home, tool store and cache with the host tracking state. No project trust changes are needed. A missing record is repaired before a tool update.

### Choose a maintenance run

| Command | Scope |
| --- | --- |
| `mise run maintenance:update` | Full update, app safeguards, audits and shell verification |
| `mise run maintenance:update --fast` | Mise, global tools and changed completions only |
| `mise run maintenance:check` | Full update preview, audits, bootstrap drift and package cleanup preview |
| `mise run maintenance:security` | Refresh tool and dependency advisories without upgrading |
| `mise run maintenance:security --apply` | Run `mise upgrade --global --vulnerable` within current constraints, then rescan |
| `mise run maintenance:sbom` | Write the native CycloneDX tool inventory to stdout |
| `mise run maintenance:storage` | Show disk usage for installers, shared downloads and Rust toolchains |
| `mise run maintenance:cleanup` | Preview cleanup, including reasons for retaining Rust toolchains |
| `mise run maintenance:cleanup --apply` | Apply eligible cleanup and measure cache and filesystem changes |

Export a point-in-time global inventory with `mise run maintenance:sbom > "$HOME/mise-tools.cdx.json"`. Its stdout is JSON by default. Rust may lack a package URL and unlocked tools can lack checksums. Desktop apps and bundled libraries are outside this export. Keep it local unless you intend to share the inventory.

The other commands accept `--json`. Fast and security runs save `last-fast.json` and `last-security.json` separately. Neither advances the full maintenance or nightly health timestamp. Health names the latest completed assessment across updates, previews and focused scans. The separate `latest_security_assessment` JSON field includes its origin and timestamp. A newer incomplete attempt triggers a warning without hiding the last good results. A successful security scan also refreshes the dependency report. Native vulnerable upgrades cover tools recognized by Mise. The extra checks for Rust and bundled dependencies remain advisory.

The tasks are global: run `mise run maintenance:update` from any directory. The task switches to your home directory before launching the updater, and the updater strips inherited Mise overrides from its child environment so host maintenance uses your global setup. A project can override a task with the same name; `mise -C "$HOME" run maintenance:update` remains available to explicitly select the host task.

You can shorten a report with `mise run maintenance:status | head -n 10`. If the reader exits early, the wrapper discards further output on that stream. Updates still finish and retain their original exit status. Use the full `--json` output when parsing a report.

## Compact terminal and report inspector

Interactive terminals use Compact automatically. Rich shows the current phase, parallel work, elapsed time and download progress in place. The step meter starts once the effective package list is known. It counts completed steps, not estimated time. The final summary separates installed changes, available updates, deferred apps and changes observed before the run. On narrow displays it stacks versions. Build numbers stand in for long app versions when both builds are known. On terminals that support hyperlinks, follow linked releases, commits, GitHub runs, advisory IDs and failure logs.

```sh
mise run maintenance:status
mise run maintenance:history --limit 10
mise run maintenance:inspect
mise run maintenance:inspect --source preview
mise run maintenance:inspect --run 2
```

The inspector reads saved results without starting maintenance. The default is the latest saved report. Choose `update`, `preview`, `fast`, `security`, `verify` or `health` with `--source`. For the numbered history, `--run 1` selects the newest full run or preview. History retains up to 60. Verification saves its latest local timings and interactive health saves its latest snapshot separately. These snapshots do not advance scheduled freshness or replace the last update.

Use **1–4** or **←/→** for Result, Audit, Time and Steps. Scroll with **↑/↓** or Page Up/Down. **p/n** move to older/newer runs. **Esc** or **q** returns to the prompt. Use `--json` to read the selected report without opening Textual. Audit distinguishes newly inventoried tools from new matches in comparable inventories. Partial coverage stays visible. Timing compares up to nine earlier successful runs with the same origin and step names. Parallel scans use full scan time when recorded, so the durations can overlap.

The bootstrap post-tools hook runs `mise run setup:terminal` to sync Rich and Textual into a private uv environment under `~/.local/share/mise-maintenance/terminal` from [uv.lock](scripts/ui/uv.lock). Repeat the command to repair the UI. It uses Mise's Python, disables builds and leaves global Python packages alone. Dependabot proposes grouped weekly UI dependency updates for review. The Mac restore test exercises a second offline sync, compact reports and keyboard navigation.

Textual loads only when inspecting a report. A missing UI, redirected output, scheduled jobs, CI, `TERM=dumb` and `NO_COLOR` keep the standard-library path. Existing verbose and JSON output stay separate. Set `MAINTENANCE_THEME=dark`, `light` or `ansi` to override background detection. Automatic mode uses the terminal palette when the background is unknown. Set `MAINTENANCE_MOTION=off` for a steady indicator with once-per-second updates.

Native app downloads show received/total MiB, percentage when known, and transfer speed. Maintenance uses macOS `lsof` to identify the download directory held open by its Mise child process and supports the older named cask cache too. Progress is saved to the detailed log every five seconds and streamed with `--verbose`.

The Python maintenance clients check HTTP response headers on each request, including redirects and errors. They close the response and stop if the length is invalid, repeated, comma-separated or combined with transfer encoding. This local safeguard leaves the installed interpreter unchanged. Interpreter advisories remain in the audit until upstream fixes are detected.

Native app update commands and direct vendor installer downloads each have a 30-minute limit. Native app previews have a two-minute limit. Direct downloads show bytes, speed and a percentage when the size is known. Curl can retry transient errors twice in the first 90 seconds. All attempts share the same 30-minute budget. This also applies to the PyMOL installer verification download.

After 120 seconds without progress, maintenance stops the observed download and continues with the other stages. Direct downloads start this timer even while waiting for the first byte. On timeout or Ctrl-C, maintenance stops the command and its children. Mise handles its own cache. Temporary vendor files are discarded, so the next run starts a fresh download and repeats verification. The log includes the command and transfer progress.

The updater compares installed state before and after each stage: Mise and global tool versions, app versions/builds, all linked native package/dependency versions, repository commits, deployed font contents, and shell completion contents. It groups changed font styles by family and shows shortened commit/build hashes in the terminal. Full values and both state snapshots stay in the JSON report. Source-revision bookkeeping alone does not count as a font update. Bootstrap and maintenance install Zsh completions for Mise and generate Codex completions from the active host CLI. The default summary shows completion changes only when the contents change.

For a successful desktop app upgrade, the saved report records the native cask versions in `native_upgrade` when Mise prints its upgrade confirmation. **Changed this run** uses the versions observed in the installed bundle. The macOS permissions notice appears once in the summary. **Dependency audit coverage** describes which tools expose a list of bundled dependencies for advisory scanning.

Failed command summaries include the operation and its diagnostic cause. Mise’s version banner and verbose-help footer stay in the log. Failed stages retain any observed partial changes. When a setup inventory section cannot be read, the report records which read failed and compares the sections it could inspect both times. Missing or unreadable state is reported as unverified, never as unchanged. Most running apps receive a native dry-run check: confirmed current apps are not deferred, confirmed outdated apps are pending until closed, and ambiguous versions are reported as unverified. Native checks use the same platform metadata and ownership rules as Mise installation. No apps are quit automatically. Repeated confirmed deferrals retain their first deferred timestamp and consecutive run count. Snapshots describe observed changes during the stage; a vendor or another updater acting concurrently can also change installed state. Clean repository updates fast-forward; dirty repositories are explicitly listed as preserved.

Maintenance checks self-updating desktop apps against their vendors even while they are open. Claude Desktop uses Anthropic’s current universal macOS release. Bruno and Macs Fan Control use the publishers’ stable GitHub releases with a matching macOS installer. GitHub Desktop and Slack use the vendor download redirect for the Mac’s architecture. Discord, Postman and VS Code use their stable update APIs. Ledger Wallet and Antigravity use the desktop updater manifests. Opera checks its full bundle build against a published stable macOS installer. iTerm2, DaisyDisk, DevUtils and ChatGPT use compatible releases from their stable Sparkle feeds. Grok Build checks the editor’s stable macOS update endpoint, and Chrome checks the fully rolled-out macOS stable release.

T3 Code uses the official `brew-cask:t3-code@nightly` cask on fresh installs and restores. The managed bundle is `/Applications/T3 Code (Nightly).app`. Maintenance reads the publisher’s Nightly release pointer and the tagged macOS updater manifest, checks the installer checksum for this Mac’s architecture, and compares the base version, date, and run number. Updates wait while the managed app is open. If the app switches channels or the Nightly feed cannot be verified, maintenance reports the reason and leaves the app in place. [T3 Code release channels](https://github.com/pingdotgg/t3code/blob/main/docs/operations/03_release.md)

Zoom Workplace uses the native `brew-cask:zoom` package. Maintenance compares Zoom’s installed build with the cask and defers an update whenever the client or a meeting helper is open. It checks again after the download and administrator authorization, immediately before starting the macOS installer. The nightly job reports when approval is needed. Quit Zoom when convenient, then run `mise run maintenance:update` in Terminal, or `mise run maintenance:zoom` for Zoom alone. A fresh Mac installs Zoom through the same cask. To enroll an existing installation, use `maintenance:zoom` before a full bootstrap.

Mise manages the Grok Build desktop editor through `brew-cask:grok-build-app` at `/Applications/Grok Build.app`. Run `grok-build .` to open the current directory in the editor. The separate `brew-cask:grok-build` package installs xAI’s terminal agent.

Spotify publishes a mutable disk-image URL. Maintenance binds the download to its HTTP ETag and uses the Mise-managed 7-Zip executable to read the app version in a temporary macOS sandbox. The first check for a new ETag inspects only the app’s Info.plist. An installation verifies the entire signed app. A failed check is reported with its cause. The JSON report retains the installed version, vendor version and release source.

When a native download retries and then Mise explicitly confirms the named cask upgrade, the report records the update. The detailed log retains the retry messages. If GitHub rate-limits a public repository lookup, maintenance retries it with a read-only request through the configured GitHub CLI. This covers MarkText releases, published Rust advisories, font metadata, and the fallback for GitHub-hosted app releases.

Maintenance tries the cask first when a closed app has an update. If the cask finishes or skips only its version comparison and the vendor still offers a newer stable release, the following apps can advance ahead of the catalog.

| Installer verification | Desktop apps |
| --- | --- |
| Publisher SHA-256 or SHA-512 for the exact asset | Antigravity, Bruno, GitHub Desktop, Ledger Wallet, Macs Fan Control, Opera, T3 Code Nightly, Visual Studio Code |
| Sparkle Ed25519 signature checked with the public key in the installed app | ChatGPT, CodexBar (publisher tap), DevUtils, iTerm2 |
| Developer ID signature on the complete disk image, verified against the installed publisher before mounting | Claude Desktop, Grok Build, Google Chrome, Slack |
| Vendor SHA-256 on the complete updater package | Discord (full stable desktop distribution) |
| Official download extracted in a macOS sandbox, followed by strict publisher and notarization checks | DaisyDisk, Postman, Spotify |

Each route requires the existing Mise receipt to allow independent app updates. Before swapping bundles, maintenance checks the incoming app’s identity, stable version or build, architecture, Developer ID, Gatekeeper assessment and cask launchers. A download race, wrong version or failed signature check leaves the installed app in place. The cask keeps ownership and its receipt records the catalog version. Chrome disk images can carry Finder display metadata on helpers. Maintenance removes only that attribute on its temporary copies and verifies every framework under strict signing rules. A preview reads release metadata. An open app waits until closed.

Discord’s manifest supplies a SHA-256 for its Brotli-compressed desktop update. Maintenance extracts the app and checks its signature, leaving Discord’s module and user data alone. DaisyDisk’s legacy Sparkle signature supplies an additional archive check. For DaisyDisk, Postman and Spotify, the extractor runs without network access and can write only to a private temporary directory. The app’s identity, installed Developer ID team and Gatekeeper assessment must all match before it is eligible for installation.

CodexBar uses its publisher’s `steipete/tap/codexbar` cask, which declares self-updates and supplies the existing CLI. An old community receipt continues to work for native publisher-tap upgrades. The signed-archive fallback requires a receipt that records self-updates. Blender’s official stable feed is checked against its exact macOS installer checksum. Its native cask continues to own both Blender and its command wrapper, and maintenance reports a vendor lead until the cask catches up. MarkText has its own verified release resolver.

OrbStack uses the installed app bundle’s `orbctl update --check`. Its exit status reports current (0) or update available (3) for the app’s configured update channel. The report saves the live bundle version and build with the check result. A check failure leaves the app in place and appears under **Check coverage**. When the app is idle, maintenance first tries Mise. If the vendor still offers an update, maintenance checks the ownership receipt and confirms the engine is stopped before running the bundled `orbctl update`. It checks availability and the installed build again afterward. Running engines and open apps wait for a later run.

When a full update fast-forwards the setup checkout, maintenance restarts once on the new verified revision before applying the remaining stages. It preserves the update lock, original inventory, repository changes and elapsed time. JSON records `setup_revision` and, on a restart, `restarted_from`. An ambiguous checkout stops the handoff. No shell restart or LaunchAgent reload is needed for script changes. On another bootstrapped Mac, use `mise run setup:sync`.

During a full preview, the independent bootstrap drift and package cleanup checks run alongside the audits. Mutations stay sequential. A parallel step’s elapsed time reflects the remaining wait when its result is collected.

Preview mode applies no updates. It reads Mise’s own eligible version from `mise version --json`, eligible global tool versions from `mise outdated --global --json`, release-age holds from `mise upgrade --global --dry-run`, the font helper’s structured plan, and native package-manager dry runs. For managed repositories it reads `mise bootstrap repos status --json` and checks the upstream revision. A branch update appears with its old and new commits once Git confirms a fast-forward. For shallow checkouts the preview can inspect up to 64 commits of upstream history in a disposable repository. Conflicts and unverified revisions appear under **Check coverage**. Releases held by the minimum age appear under **Waiting** with the eligibility time reported by Mise. If that lookup fails, the preview keeps the eligible version list and explains the gap under **Check coverage**. Available versions are separate from installed changes. Native plan formats that cannot be interpreted are flagged, with their full output kept in the log. MarkText retains its verified release resolver. Full command logs and JSON state reports are always saved locally.

```sh
# Show every stage and underlying command output live, while also saving the log:
mise run maintenance:update --verbose

# Emit a JSON report on stdout (suitable for redirecting or piping):
mise run maintenance:update --json
mise run maintenance:check --json
mise run maintenance:status --json

# The status command displays the most recent update without running updates:
mise run maintenance:status
```

Use `mise run TASK --help` to see the flags each maintenance task accepts. Place `--verbose` and `--json` after the task name. They can be combined: the JSON report goes to stdout and command output goes to stderr. `changes` lists observed installed changes, `planned_changes` lists available updates, and each stage retains its `before`/`after` snapshots and any verification errors. Reports include `schema_version` of `5`; older reports are displayed without inventing change details. Preview mode also accepts `--verbose`, which exposes the underlying update plans. JSON stdout contains no progress messages or log-path trailer; the log path is included in the report. `last-run.json`, `last-check.json`, `last-manual.json`, and `last-scheduled.json` live in `~/.local/state/mise/maintenance/`; command output is kept in `~/Library/Logs/mise-maintenance.log`.


Maintenance pulls clean configuration and shell checkouts first. Nightly runs and `mise run setup:sync` always reconcile bootstrap. Manual updates can reuse a successful reconciliation for up to 24 hours. Reuse requires clean repositories, the verified revision, matching configuration, Git settings, Mise binary and agent files, loaded services, installed tools and command line tools. Missing evidence forces a fresh check. Repeated runs keep the original reconciliation timestamp. Each run still stages fonts and applies dotfiles once. Dedicated stages verify MarkText and PyMOL and generate completions after tool upgrades. A fresh bootstrap runs those tasks in its final hook. Bootstrap reconciles tools, repositories, hooks, and services; guarded package stages apply missing declarations and upgrade existing ones, letting Mise resolve dependencies. Dirty checkouts are preserved with a visible note, never reset or automatically committed. Removing a manifest entry does not automatically delete its application data or uninstall its package.

`setup:sync` performs the same complete reconciliation and update as `maintenance:update`. Nightly runs avoid reloading their own LaunchAgent mid-update; run `setup:sync` after changing the agent's schedule or arguments. The health command checks the installed Mise configuration, the running tool watcher, the loaded nightly agent and its scheduled argument, the last service exit codes, Mise doctor warnings, and a successful scheduled report no older than 36 hours. It exits nonzero when attention is needed. A manual update never overwrites the scheduled report. A sleeping/offline Mac can legitimately report stale maintenance; running a manual update does not pretend to repair that evidence.

If another run holds the maintenance lock, manual updates and previews return immediately. The nightly agent waits up to two minutes. If the lock stays busy, the agent exits with temporary-failure status 75 and records the time in `last-scheduled-skip.json`. Health shows the missed attempt until a later scheduled run finishes and evaluates freshness using the last actual nightly run.

A routine Mise self-update notice shows the installed and eligible versions in `maintenance:health` and keeps a healthy service check green. Other doctor warnings and failures still require attention. Both health and preview leave installation to Mise’s automatic updater or the next scheduled maintenance run. Run `mise run maintenance:update` to apply eligible updates immediately. These paths honor the configured 24-hour minimum release age.

The most recent 60 reports (updates and previews) are retained under `history/`. `maintenance:history --limit 20` shows origins and counts, and `--json` provides full reports. Installed changes during a run remain separate from `since_previous_run`: observed changes between the preceding update's final inventory and this run's initial inventory. The latter can come from Mise's background watcher or app self-updaters; no actor is inferred. Unreadable stages are excluded from that comparison and retain explicit inventory errors. Reports from before this feature provide no baseline, so the first new run makes no between-run claims.

The command log and both launchd output logs rotate at the start of maintenance after exceeding 5 MB, keeping one previous copy each. Launchd logs use copy-and-truncate rotation so their open file descriptors remain valid. Limits are applied between runs; an unusually verbose single run can exceed the threshold until the next invocation.

```sh
mise run maintenance:health --json
mise run maintenance:history --limit 20
mise run maintenance:history --json
```

The `shell:completions` task renders Codex’s static Zsh completion through the isolated `shellgen` profile. Only the generator enables experimental features. It checks the completion header and Zsh syntax before replacement and falls back to the CLI renderer if needed. Tab completion works without a profile or experimental setting.

## Inspect the host setup

Full checks, full updates and security scans include the private Rich and Textual environment as `terminal`. The existing OSV batch receives an inventory built from installed distribution metadata. Incomplete scanner coverage is reported. Run `mise run maintenance:dependencies --tool terminal --verbose` for details. Dependency updates go through `scripts/ui/uv.lock` and the usual repository checks.

Health and full previews compare installed versions with the lock and check recorded Python source hashes. A full update repairs a missing or inconsistent environment using the verified, unchanged project and lockfile. If the UI is unavailable, interactive commands explain the fallback and continue in plain text. Run `mise run setup:terminal` for an explicit repair. JSON remains machine-readable.

Manual updates, nightly updates, and previews run `mise audit --inactive --json` from the home directory after the global tool step. The audit includes active and retained tool versions. Inactive matches appear separately in `results.audit.inactive_vulnerabilities`. Security upgrades target active global versions only. Each finding shows the tool, installed version, advisory ID, description, and any fixed versions listed by OSV. A listed fix may still be outside the eligible release range. Tools without an advisory source appear under **Check coverage**. Coverage is limited to Mise tools and excludes desktop casks and native formulae.

When Mise lists Rust as unchecked, maintenance also checks the Rust project’s published repository advisories for the compiler, standard library, and Cargo. It reads the active `rustc -Vv` and `cargo -Vv` releases and commits. For each retained stable version it resolves those executables with `rustup which --toolchain` and records `results.audit.inactive_rust_checks`. The audit leaves project pins and Rustup defaults unchanged. Every run refreshes the advisory lists. A verified Cargo crate version can be reused for the same source commit. For Cargo’s 0.x advisory ranges it reads the crate version from the upstream manifest at the installed Cargo commit. The JSON report includes source URLs, versions, commits, and the number of advisories evaluated under `results.audit.rust_checks`. Matches describe affected versions. Platform-specific conditions appear in the linked advisory. This check covers those two repositories. Project dependencies, rustup, and optional components have separate advisory coverage. [Rust project advisories](https://github.com/rust-lang/rust/security/advisories) · [Cargo advisories](https://github.com/rust-lang/cargo/security/advisories)

Findings are printed even when the update itself succeeds. An unavailable or unreadable audit fails the audit step and the overall command, and other stages continue. Reports store the audit under `results.audit`. Use `mise run maintenance:status` to see the most recent update or `mise run maintenance:history` for advisory counts from past runs. Service health reports the last update’s audit separately. The existing 24-hour update policy still applies. To query OSV directly, run `mise -C "$HOME" audit`. [Mise audit reference](https://mise.jdx.dev/cli/audit.html)

Maintenance also runs a separate dependency scan alongside the tool-version audit. These checks overlap independent work on fonts and apps. Tool upgrades finish first and Rustup waits for both scans. The JSON field `scan_seconds` includes overlapping time. It discovers every version in `mise ls --global --current --json` and scans its installation directory inside the user’s Mise install store. Adding a tool to the global configuration automatically includes it on the next run. External links, devcontainer workspaces, desktop apps and the native package prefix are outside this scan. OSV-Scanner itself is installed and updated by Mise.

The cache under `~/Library/Caches/mise/maintenance-inventory` stores recovered dependency evidence only. The key covers the collector, scanner identity and installed file metadata. Changes trigger fresh collection. Incomplete collection is retried, and damaged entries are rebuilt. Each full or security run still scans installed files and checks live advisory data. The JSON field `results.dependency-audit.inventory_cache` counts evidence hits and misses.

Google’s OSV-Scanner reads installed package metadata, binary inventories, lockfiles and software bills of materials. A Cargo receipt for a locked crates.io install also allows maintenance to verify the exact published crate archive’s SHA-256 and read its packaged `Cargo.lock`. That lock can include optional, build or platform-specific dependencies. For binaries that retain Cargo registry paths, maintenance can recover additional names and versions. Those paths give partial evidence. Embedded Rust inventories take precedence for the same binary. OSV receives package identities for advisory lookup. The scan uses static data with dependency resolution and call analysis disabled. [Supported OSV-Scanner artifacts](https://google.github.io/osv-scanner/supported-languages-and-lockfiles/)

Run `mise run maintenance:dependencies` to read the most recent completed dependency scan. Maintenance keeps it in `last-completed-scan.json` across interrupted or failed attempts and recovers older scans from retained history. If the latest attempt missed or failed the scan, the command exits 1 and shows its time alongside the previous findings. JSON adds `latest_attempt` (including a partial scan when available), `last_completed_at`, and `last_completed_run_at`. Older reports supply the run finish time only. A fresh preview refreshes the scan. Recording a review requires a completed scan in the latest attempt. The overview shows direct interpreter/tool advisories separately, followed by verified actions, new or changed evidence awaiting review, and workflows assessed as relevant. Use `--verbose` for every finding, or `--json` for the full package inventory and structured evidence. Releases and advisories continue to appear in the raw scan after review.

Each finding shows any published fix in the OSV interval and release line containing the installed version. For 0.x packages, the minor line is used. The full upstream fix list is preserved in JSON. Unsupported or ambiguous version schemes stay unverified. Mise checks the owning tool’s eligible release under the global update policy. When a candidate is already installed locally, its package inventories can be compared directly. For stock Aqua tools, maintenance can also stage an eligible binary in a disposable home with `mise install-into`. A verified fix requires a newer patched dependency in every corresponding source, plus a candidate scan clear of the advisory and its aliases for that package. Missing evidence, a lockfile alone, and download failures leave the fix unverified. No candidate becomes active during preview.

When a tool bundles multiple versions of one dependency, reopened findings compare each version with its own review from the last reviewed build when available. Only an exact match on all review inputs keeps a decision active.

To record a decision, get the review ID from `--tool NAME --verbose`, then supply an assessment and the evidence behind it. The four assessments are `relevant`, `outside`, `unconfirmed`, and `notice`.

```sh
mise run maintenance:dependencies --review REVIEW_ID --assessment outside --reason 'The reviewed build excludes the affected feature.'
```

Reviews live in `~/.local/state/mise/maintenance/dependency-reviews.json` with user-only permissions. A new Mac starts with an empty review history. A change in the owning tool version, installed file contents, dependency version, advisory record, scan evidence, or system target reopens the finding. The build digest covers regular installed files and symlink target paths and skips generated Python bytecode. Reopened findings show the previous assessment and reason, plus changes in the tool, dependency, build, advisory, platform or scan evidence. The overview groups these by tool release. New reviews store the evidence they used. For older reviews, a scan recovers that evidence from an exact matching review token in retained history and saves it locally. Missing historical inputs stay unknown. Review notes describe the workflows that were inspected. Reassess a note if your usage changes. Historical maintenance results retain the assessment recorded at the time of each scan.

```sh
mise run maintenance:dependencies --tool python           # Findings for one installed tool
mise run maintenance:dependencies --tool zpl --verbose    # Evidence paths and advisory links
mise run maintenance:dependencies --verbose              # Every finding grouped by tool
mise run maintenance:dependencies --json                 # Full saved inventory and findings
```

`--tool` accepts a Mise ID, display name or unique prefix. Add `--json` to export the selected tool’s record. A match counts one advisory group for a package version in one owning tool. Multiple copies and aliases count once. The advisory score describes the dependency. Exposure depends on how the tool uses it. Maintenance picks up fixes through eligible releases of the owning tool. Preview results include `results.dependency-audit`, and scanner failures appear alongside independent checks.

Run `mise -C "$HOME" bootstrap status --missing` to see which declared resources differ from the machine. The exit status is nonzero when there is drift. Use `mise run maintenance:check` to preview available version updates.

## Configuration drift and cache retention

`maintenance:health` and `maintenance:check` compare the machine with the global manifest using [bootstrap status](https://mise.jdx.dev/bootstrap.html) and the [bootstrap plan](https://mise.jdx.dev/cli/bootstrap/plan.html). The report includes the scope and date of the last recorded apply. Hook actions that always run are excluded from drift. A dirty repository needs review before an update can fast-forward it. Health reports a nonzero status when attention is needed. The preview reports differences without applying them. Look under `checks.bootstrap-drift` or `results.bootstrap-drift` in JSON.

Mise keeps the shared CLI download cache bounded with `download_cache_max_size = "512MiB"`. Full updates run native [cache pruning](https://mise.jdx.dev/cli/cache/prune.html) with a 14-day last-access threshold. Previews use `--dry-run`. During maintenance, desktop package installs use a temporary cache, cleaned on exit including normal failure or interruption. This scope leaves CLI downloads and installation receipts intact. Direct bootstrap commands outside the wrapper can still create persistent installers.

Every package row is validated before cleanup, including results returned with exit code zero. An incomplete inventory blocks cleanup and manager-wide package operations. Individually verified casks can continue. A local package exclusion also applies to before-and-after app snapshots.

After a successful scheduled update, at most once every seven days, maintenance runs the same policy as `maintenance:cleanup --apply`. The detailed record is `~/.local/state/mise/maintenance/last-cleanup.json`.

- If shared downloads exceed the target, Mise prunes only that cache with a one-hour threshold. Fresh entries may temporarily exceed the target.
- Completed installers for declared casks with a Mise receipt can be removed after one hour, including the newest copy. The cleaner skips open, replaced, partial and linked archives. It never empties Downloads or removes installed apps.
- `mise prune --configs` forgets missing tracked configurations. General tool pruning follows Mise’s normal grace period. Native package removal is review-only. The brew and cask previews ignore only the validated standalone MarkText and PyMOL resolver manifests, scoped to those preview commands. No global trust or ignore rules are added.
- Native `prune.exclude = ["rust"]` leaves Rust removal to the guarded cleanup. Rust cleanup considers only standard Apple Silicon release toolchains with a corresponding Mise link. It protects active/default versions, the two newest releases, overrides and project pins, custom components or targets, busy toolchains and recent installations. It rechecks eligibility before calling Mise. Checks include tracked host configs and version declarations under `~/code`, `~/Developer`, `~/Projects`, `~/Documents`, `~/Desktop` and `~/src`. To include additional roots under your home, set `rust_project_roots` under `[vars]` in the manifest to a colon-separated list. Keep any projects outside those trees in mind before enabling cleanup on another host. An incomplete project scan retains Rust toolchains.
- The space report separates the change in the cache from the change in available disk space. APFS snapshots, shared blocks and concurrent writes can make those numbers differ.

### Machine-specific overrides

Maintenance reads the effective package set from Mise before starting desktop checks. Beginning with [Mise 2026.12.16](https://github.com/jdx/mise/releases/tag/v2026.12.16), an optional entry in the ignored `~/.config/mise/config.local.toml` can omit an inherited package on one Mac while leaving the installed app and shared manifest alone. For example, to exclude Spotify on that computer only, use

```toml
[bootstrap.packages]
"brew-cask:spotify" = { skip = true }
```

Check the result with `mise -C "$HOME" bootstrap packages status --json` and `mise run maintenance:check`. Remove the override to resume management. No exclusions ship enabled. Native `on_change` applies to bootstrap files and directories. This setup manages shell files as dotfiles and uses input and output checks for generated content.

## Release configuration changes

The Mac and new restores follow `verified`. Submit changes to `main` from a separate development checkout so the active shell stays on the tested branch. The four shell startup files are symlinks into the live repository. `dotfiles status` and `dotfiles diff` show edits made directly on the Mac. Preserve those changes in your development checkout before syncing. Maintenance skips dirty repositories.

```sh
git clone --branch main https://github.com/trevordcampbell/mise-setup.git "$HOME/code/mise-setup"
cd "$HOME/code/mise-setup"
# Edit and review your changes, then stage only the intended files.
git add config.toml
git commit -m "Update host setup"
mise run setup:publish --sync
```

`setup:publish` takes a clean, committed development checkout on `main`. It checks the GitHub origin, refreshes the comparison branches, runs local checks and pushes the tested commit. It never stages or commits files. GitHub verification and promotion run asynchronously. Use `--repo /path/to/mise-setup` to specify the checkout from another directory. A normal Git push still triggers the same hosted checks.

Without `--sync`, the existing nightly maintenance picks up the published revision. With `--sync`, a separate local process checks every 45 seconds for up to 75 minutes. It fast-forwards only the clean installed `verified` checkout when remote main, verified and the release tag all point to the submitted commit. It respects the maintenance lock and stops on supersession or local edits. Its log is in `~/.local/state/mise/maintenance/sync-<SHA>.log`. Rerun the command on the same pushed revision to resume after a reboot. A checkout sync makes scripts and linked files available immediately. Normal maintenance applies new packages, services and other resources. Run `mise run setup:sync` to apply those and run a full update now.

Only a successful push or explicitly dispatched verification on the latest `main` revision promotes it. The write job runs separately after all required checks for that exact revision pass. It fast-forwards `verified` and publishes a `verified-<full SHA>` tag atomically. A failed test, pending runner, divergent branch or stale checkout leaves the published version unchanged. For an unassigned hosted macOS runner, the retry workflow checks the job annotation, revision and run attempt. It retries only that job and its dependents, at most twice. A test failure, manual cancellation, superseded revision or missing evidence blocks the retry. Sync a clean Mac with `mise run setup:sync` or wait for scheduled maintenance.

To undo a released change, use a clean development checkout on `main`. Choose a previously verified full SHA from `git tag --list 'verified-*'`. Run `sh scripts/rollback-verified.sh FULL_SHA`, review the resulting commit and push it to `main` for the same verification. This restores the tracked configuration tree in a new commit. It leaves application data, installed versions and local preferences alone.

Use `mise run maintenance:health` to compare the installed revision to GitHub’s `verified` and `main`. A new commit on `main` waits for promotion. Each update reports its installed revision and whether it reused a previous bootstrap check.

## GitHub Actions updates

The verification workflow runs `mise x arbitre@latest -- arbitre --profile correctness --shellcheck '' --no-color` alongside the test matrix. Arbitre is also a managed global tool. Every day at 09:41 UTC, GitHub requests a full restore test on the published `verified` revision. Tuesday adds a check against current upstream shell plugins. The default full probe can also run with `gh workflow run verify.yml -f published=true`. To exercise upstream plugins on main, use `gh workflow run verify.yml -f upstream=true`. These runs cannot publish a new revision.

Dependabot checks for action releases every day at 00:17 Toronto time, ahead of the 03:00 Mac maintenance window. Routine releases have a one-day cooldown and share a pull request. Keep each external action on a full commit SHA with a full version comment, e.g. `owner/action@<40-character SHA> # v1.2.3`.

After Linux and macOS pass, a separate job reads the proposed files as data. It accepts only changes to existing pins that match each publisher’s latest stable release, including major releases. It checks the PR author, repository, tested revision and target branch. Changes to commands, permissions, action names, other files, or stale revisions require review. Job credentials come from GitHub. No personal access token is needed.

The merge job checks the current base and merges only the tested head. It explicitly starts verification on `main` because GitHub suppresses push workflows for merges performed with the workflow token. Both Linux versions and Arbitre run again. The trusted bot dispatch may reuse the original macOS job for six hours only for an exact tree match with the tested PR merge. The policy checks the publisher pins again, the bot identity and merge, the PR base and head, the checked out merge parents, the two successful macOS smoke steps, and the entire tree. Changed or missing evidence requires a new Mac job. After both capacity retries are exhausted, inspect the cancelled job before retrying. To retry verification of a merged change, run `gh workflow run verify.yml --ref main`.

## GitHub authentication

Mise asks the installed global GitHub CLI for authentication only for github.com. Its private credential command uses the stable global installation link without a recursive shim. Missing CLI or login falls back to public access. The native OAuth shell export is disabled. No secret belongs in this checkout, reports, or a launchd environment.

Tokens, passwords, SSH keys, shell histories, recordings, and app data are not stored here. Keep machine-specific private shell settings in `~/.config/zsh/local.zsh`, which the Zsh startup file sources if present. GitHub authentication stays in GitHub CLI's local credential storage. Sign in with `mise exec -- gh auth login --hostname github.com --git-protocol https --web` when you want to push changes; reading and restoring this public repository works without authentication. This checkout uses GitHub's noreply commit identity to avoid exposing a personal email address. The previous public dotfiles repository remains a historical snapshot; this repository is now the active configuration.

## Verification

Run these commands on your Mac. The default target is the installed checkout. Use `--repo` for your own trusted development copy, including uncommitted working files. Tests execute code from that checkout. A temporary home keeps test settings separate from the live configuration.

```sh
mise run setup:verify
mise run setup:verify --full
mise run setup:verify --repo . --plan
mise run setup:verify --repo .
mise run setup:verify --repo . --quick
```

The default check uses the local `origin/verified` reference and considers unpublished commits, staged and unstaged changes and new unignored files. `--plan` lists the paths that require a Mac without running tests. A matching installed checkout or a portable change gets quick verification. Missing comparison data or a host change selects full verification. Use `--quick` or `--full` for an explicit local override. These options never change hosted requirements.

Quick verification runs Arbitre, shell syntax, configuration and task validation, and the test suite. In full mode, after the inexpensive checks, the tests run alongside the restore preview with fresh runtime downloads and the pinned shell checks. Each suite uses a separate home on the same Mac. All must pass. Local verification alone never publishes a revision.

### What requires macOS

The planner compares the entire unpublished delta against `origin/verified`. Only regular-file edits or additions on the exact allowlist in `scripts/verification.py` can use Linux alone. This includes the README, isolated terminal and reporting helpers, numeric comparisons and selected portable tests. Changes to the manifest, workflows, shell, installations, orchestration or policy require the full matrix. So do unknown paths, deletions, file mode changes and inconclusive comparisons. Manual verification of main always requests macOS except for validated Dependabot reuse.

### Follow-up pushes and status

A push to `main` preserves the running verification and keeps only the newest pending push. A superseded run can finish its checks without publishing. If the next commit differs from that tested revision only by portable changes, the planner can reuse a successful Mac job for six hours. It checks the same repository, main push, workflow, ancestor revisions, exact checkout, runner label and both successful smoke steps. Partial, stale or missing evidence requires a new Mac. The Linux versions and Arbitre still run for the new commit. The earlier Mac run number appears in the follow-up job names and health report. Pull requests and scheduled probes cannot supply this evidence.

`mise run maintenance:health` reports the latest main verification, cumulative Mac queue and execution times, retries, publication, and the last confirmed Mac restore test. It distinguishes published-setup probes from upstream-only checks. The JSON report includes run links and timing in seconds under `checks.bootstrap-ci`. Missing evidence, failed probes and restore tests older than 48 hours warrant attention. When a workflow is still queued the installed revision remains in place.

The macOS workflow runs the full terminal doctor in a temporary home with real Zsh plugins, Mise, fzf, eza, Worktrunk, Python and Node. It switches to a disposable Git worktree and back. Small completion fixtures stand in for the desktop tools absent from the runner. The installed doctor checks the live completion files.

```sh
mise exec -- python "$HOME/.config/mise/tests/test_maintenance.py"
mise exec -- python "$HOME/.config/mise/tests/test_fonts.py"
mise -C "$HOME" doctor
mise -C "$HOME" bootstrap --dry-run
```

GitHub Actions always tests Linux with Python 3.11 on the compatibility Mise version and Python 3.15 on current Mise. Full verification also tests macOS 26 on Apple Silicon with Python 3.15 and current Mise. Verification jobs use read-only repository permissions. Only the promotion job gets contents write permission on a successful main push. The disposable macOS test previews bootstrap, exercises supported machine-local exclusions and file change hooks on temporary fixtures, and verifies the current interpreter bundles. It never applies the desktop manifest.

# Developer Toolbox Inventory

A scalable Python terminal application for development workflows. It scaffolds projects,
builds and deploys them, runs a project's own commands, and maintains itself — shipped as
`dti` (`company_tui`) with one third-party runtime dependency (`textual`).

**Architecture map:** [gitdiagram.com/jnsbnmndz/ikaika_tui](https://gitdiagram.com/jnsbnmndz/ikaika_tui)
shows the full module graph and call boundaries before you open a file.

## Where to start as a contributor

- **Two consoles, one execution path.** `python -m company_tui` opens the interactive
  [Textual](https://textual.textualize.io/) UI (`TuiConsole`); `list`, `doctor`, and `check`
  run through `PlainConsole` as plain, synchronous, scriptable stdout with no terminal
  takeover and no `textual` import cost.
- **Project-driven commands via `dti.script.json`.** Any target workspace can declare its own
  commands, arguments, and optional `@dti:` interactive list or two-pane browser streams in
  `dti.script.json`, while workspace-scoped settings live in `dti.toml`.
- **Single source of truth for identity and versioning.** The version lives in `VERSION` at
  the repository root (`x.y.z+n`, read by `presentation/branding.py` — never hardcoded here).
  Every product name, CLI alias, and install slug derives from `APP_SLUG` in
  `domain/naming.py`.
- **Read these before changing behavior.** **`CLAUDE.md`** sets the working rules for this
  repository, **`docs/decisions/`** records why boundaries and protocols were chosen, and
  **`docs/pitfalls.md`** documents the failure modes that already bit once.

## Run

Python 3.11 or newer.

```sh
python -m company_tui                  # interactive Textual UI
python -m company_tui --start scripts  # open straight on a capability
python -m company_tui list             # plain stdout, scriptable
python -m company_tui doctor           # plain stdout, scriptable
python -m company_tui check            # the gate: tests, list and doctor
python -m company_tui --version
```

```sh
python -m pip install -e .   # installs two names for one entry point: dti, company
python -m unittest discover
python -m company_tui check --install-hook   # as a pre-push hook
```

An installed copy is started by typing `dti` in any new terminal — the installer puts its
directory on PATH.

## Structure

```text
company_tui/
├── application/      orchestration, capability and template-pack registries
├── capabilities/     independently executable features (scaffold, build, deploy, scripts,
│                     settings, doctor, app_setup, updates, advanced)
├── domain/           stable models and interfaces
├── infrastructure/   operating system and external tool adapters
├── presentation/     Ui protocol, PlainConsole (stdout), TuiConsole (Textual)
├── templates/        one versioned template pack per stack
├── bootstrap.py      dependency composition
└── cli.py            command-line entry point
```

Dependencies point inward: presentation and infrastructure implement the edges, application
coordinates, and the domain stays independent of concrete tools. Every interactive step is
`async` — `Application.run()`, `Capability.execute()`, `TemplatePack.scaffold()`/`.build()`
— which is what lets one capability run unchanged against either console.

## The interface

- `presentation/branding.py` holds the theme, tagline and version; `presentation/chrome.py`
  is the frame, header and footer every screen is composed inside.
- **Every key hint is also a button.** A hint reads its label back into the key it sends, so
  the mouse reaches everywhere the keyboard does and a hint cannot drift from what it does.
- **Every context has its own tabs**, numbered from one, and a tab outlives its run — the
  output, the time it ran, and the form still holding what you typed. `Ctrl+B` lists every
  run there is. Esc is always one step back; from a run panel it leaves the run going.
- **No emoji**, ever — terminals disagree about their width, which shifts every column
  after them. Line art from `presentation/icons.py` instead, enforced by
  `tests/test_glyphs.py`.

## Interactive lists

A command's output is dead text, so anything browse-shaped — walking folders, picking from
results — means re-running it with a different argument each time and holding the last
listing in your head. A command can instead hand over a list of rows and be told which one
was picked, without exiting.

**Two things must both say yes**, and either alone changes nothing:

1. `interactive_lists` in **[09] Advanced**, on by default (set to off to opt out).
2. `"interactive": true` on that command in its `dti.script.json`.

With both, the child gets `DTI_INTERACTIVE=1` and an stdin pipe. It may then print:

```
@dti:rows {"title":"Project Files","hint":"Enter opens",
           "rows":[{"id":"1","label":"00_BIM","kind":"folder"},
                   {"id":"10","label":"Deck.pptx","kind":"file","detail":"v1  97 MB"}]}
```

The toolbox draws a real list — arrow keys, Enter — and writes back one line:

```
@dti:pick 10
```

Then it keeps reading: the command prints another block, or `@dti:end` to go back to plain
streaming. Esc answers with nothing and stops the command.

Any line that is not understood — an unknown verb, broken JSON, a row with no `id` — is
printed as ordinary output rather than breaking the view, so a command written for a later
version cannot break an older toolbox. `id` is opaque and echoed back verbatim; `kind` and
`detail` are presentation only.

### A list can answer itself

Some questions have a right answer when nobody is at the keyboard — retry or give up,
overwrite or skip, keep going or stop. The command says so on the same payload:

```
@dti:rows {"rows":[{"id":"retry","label":"Try again"},{"id":"stop","label":"Stop"}],
           "timeout":20,"default":"stop"}
```

The hint line counts down and names the winner (`20s → Stop`), and on expiry the toolbox
writes back `@dti:pick stop` like any other answer. **Any interaction ends the countdown for
good** — an arrow key, a click, the pointer moving onto another row — because a choice taken
away part-way through reading it is worse than never offering to answer it.

`timeout` without a `default` naming one of these rows is **ignored entirely and the list
waits**. Never row zero: silently picking the first one is how somebody loses what they
meant to keep.

This is a **third** switch, `timed_prompts`, also in **[09] Advanced** and on by default.
With it off — or on an older toolbox, or in a plain terminal — the list renders and waits
exactly as it does now, and the extra fields are dropped before the screen ever sees them.
A command is never told whether its countdown is live, so nothing can be written to depend
on one (`docs/decisions/0005`).

### A command that is a place rather than a run

Some commands are not "configure, run, read output" — they are somewhere you move around
in. A remote file store, a bucket, a package registry, a database's tables and rows, a log
archive, a branch's history: any navigable hierarchy. A script entry can say so, and the
toolbox opens a **two-pane browser** instead of the configuration form and the terminal:

```json
{ "view": "browser" }
```

Breadcrumb across the top, tree on the left, a table on the right whose columns the command
declares, an action bar showing only what is available right now, and a status line. No
terminal pane, no Run button. A **fourth** switch, `browser_view` in **[09] Advanced**, on
by default, and the manifest has to say `"view": "browser"` as well.

The command owns all of it. The toolbox fetches nothing and knows nothing about what is
being browsed — it draws the rows a command sends and reports what the user did:

```
@dti:view    {"columns":[{"key":"name","label":"Name","grow":true},
                         {"key":"size","label":"Size","width":10,"align":"right"}],
              "tree":[{"id":"root","label":"Root","parent":null}]}
@dti:rows    {"breadcrumb":["Root","Reports","2026"],
              "rows":[{"id":"r-1","cells":{"name":"march","size":"4.2 MB"},"kind":"leaf"}],
              "actions":[{"id":"add","label":"Add","key":"a"},
                         {"id":"remove","label":"Remove","key":"r","danger":true}]}
@dti:status  any one-line message the command wants under the list
@dti:end
```

and reads back one line per thing the user did:

```
@dti:open r-1                 a row was entered
@dti:action remove r-1        an action was run, on that row
@dti:action add               an action was run on where the user is, not on a row
```

A few rules make this work for a command listing database tables as well as one listing
files:

- **Actions are per-listing, never hardcoded.** The bar shows exactly what the last
  `@dti:rows` declared and nothing else, so a command that varies its actions by location
  — permissions, state, node type — gets that for free, and the toolbox never learns why.
- **`danger: true` is styling only.** The confirmation stays with the command, sent as an
  ordinary `@dti:rows` pick-list (with the countdown above, where `timed_prompts` is on) and
  shown as a modal over the browser. The toolbox never invents its own "are you sure": only
  the command knows what is about to happen.
- **A listing carrying `breadcrumb` is the pane; one without it is a question over it.** The
  key being present is what decides, so a browser at its own root is still a pane.
- **Cells are strings.** A command already decides that 4402816 bytes reads as "4.2 MB".
- **One text-input verb, used sparingly.** `@dti:ask {"prompt":"...","value":""}` for a
  value nothing can list — a name for a thing that does not exist yet — answered with
  `@dti:answer <text>`, or `@dti:answer` alone for a cancel. Everything else here is a row
  or an action.
- **`@dti:rows` blocks until the user acts**, so anything the command wants shown beside it
  goes first. A status set that way stays up until it is replaced.

Plenty of things you browse also have a body worth reading in place — a record's fields, a
document's text, a change's diff, a run's log. A row may carry one:

```
@dti:rows {"breadcrumb":["main"],
           "rows":[{"id":"c1","cells":{"sha":"9f21ab4"},
                    "detail_body":"diff --git a/x b/x\n@@ -1,2 +1,3 @@\n-was\n+is"}]}
```

It appears in a pane beside the contents while that row is selected, and the pane is gone
when the selected row has none. Two things about it are deliberate:

- **Plain text.** A pane that rendered markup would be making typographic decisions about
  content whose meaning it does not know. A command that wants emphasis can spend a blank
  line on it.
- **It scrolls and it never re-wraps.** Content appears exactly as it was sent, with
  horizontal scrolling where lines are too long. This is not cosmetic: a unified diff
  re-wrapped at the pane's width stops lining its `+`/`-` column up and becomes unreadable
  at the moment somebody is relying on it, and the same is true of log output, fixed-width
  tables and stack traces.

A listing whose bodies are too big to send inline says `"detail": "on-demand"` instead and
carries none. DTI then writes `@dti:detail <rowId>` once the selection settles on a row it
has no body for, and the command answers with a fresh `@dti:rows` carrying it. Absent,
nothing is requested and nothing is shown. `MAX_PAYLOAD` applies to these lines like any
other, which is what this exists to stay under.

For a value that is a note rather than a name, `@dti:ask` takes `"multiline": true`:

```
@dti:ask {"prompt":"Review note","value":"","multiline":true}
```

The answer comes back on today's single line, with newlines written `\n` and backslashes
doubled. **Decode it left to right, once** — or with your language's string unescape. A
two-pass replace in the wrong order turns `C:\new` into a newline, which is why the
backslash is escaped at all:

```python
out, i = [], 0
while i < len(text):
    if text[i] == "\\" and i + 1 < len(text):
        out.append("\n" if text[i + 1] == "n" else text[i + 1]); i += 2; continue
    out.append(text[i]); i += 1
```

Both of these are parts of the browser, not features of their own: they are behind the same
`browser_view` switch and there is no third flag. Both are ignorable — a command sending
`detail_body` to a build without the pane loses the pane, not the listing, and one sending
`multiline` to an older build gets a single-line box. And `detail_body` is **display only**:
nothing in it is editable, so changing something is still an action plus the command's own
confirmation, which is what keeps that rule worth having.

With `browser_view` off — or on an older toolbox — a `"view": "browser"` command still runs
as an ordinary script: the form and terminal appear, `@dti:view`, `@dti:status` and
`@dti:ask` are printed as text, and `@dti:rows` is the pick-list it always was (a row with
only `cells` is labelled by its first cell so it stays legible). **Read the verb of the line
you are sent** — `@dti:pick`, `@dti:open` or `@dti:action` — and one command works on both.
Nothing else tells it which surface it got, which is what stops a command being written to
require the browser (`docs/decisions/0006`).

The switch is an environment variable rather than a flag so **the same command run in a
plain terminal sees nothing set and prints its ordinary human-readable output**. Both
surfaces stay clean.

Not a pty: no cursor control, no full-screen apps. It is a list protocol.

## The builder

**[10] Builder** opens a page in your browser for everything the toolbox keeps in its
settings file — with real add, update and delete:

```
python -m company_tui --start builder
```

- **Design.** Named themes: add one, duplicate it, rename it, delete it, switch between
  them. Ten colour tokens each, with a live preview of the menu as you pick.
- **Menu.** Drag the cards into the order you want, untick the ones you never use, choose
  how many go across.
- **Window.** The size it opens at and the size it is held to. The preview takes that
  shape, so a window too short for the cards you have chosen shows as one.
- **Workspace.** Workspace root, bundle prefix, scripts root.
- **Packs.** Template packs and script repositories — add a stack, edit its clone URL and
  ref, turn watching on or off, delete one.
- **Commands.** The project's own `dti.script.json` — add, rename and delete commands,
  edit the lines each one runs, and turn on the list protocol or the browser view for it.
- **Updates.** Repository, API host, channel, installer pattern.
- **Experimental.** The three flags, with what each one needs from a command.

Three things worth knowing:

- **It edits the settings document — the same one App Setup exports and imports.** Every
  field goes back through the same reader that validates the TUI's own forms, and is saved
  through the same path. The browser is a second *editor*, never a second answer about what
  a setting is. Anything it will not take is listed on the page and in the terminal, with
  what was kept instead.
- **Screens are not designable here.** They are hand-written Python with a reason recorded
  behind most widgets, and a drag-and-drop editor over them would be a code generator
  writing files nobody should then edit. What the builder designs is the theme, the window
  and the grid.
- **The page is served to this machine only**, on an ephemeral port, behind a one-time
  token, for as long as that run lasts and no longer. It writes nothing itself.

**Which settings file?** Three, and the first that exists wins outright — the project you
are working on, then the toolbox's own directory, then your home. So a repository can commit
a `dti.toml` and anyone who drives it gets its theme, its menu and its template sources. The
"Save to" list only offers a project you are actually driving while you are driving one.

**Editing commands** writes only what the page shows — the description, the lines it runs,
and the two flags. A command's arguments, template, path and messages are kept exactly as
they were, at the file's own indent. Renaming a command **moves** it rather than rebuilding
it, so its template and arguments come with it; where it referred to itself as
`${oldname.args.something}`, the builder says so, because those have to be changed by hand.
It will not create a manifest for a project that has none — that is what scaffolding a
project does.

Settings are in force as soon as you save. How the interface *looks* is read when the app
starts, so the theme, the window and the grid arrive next launch — the browser preview is
where you watch those while you work — it draws the menu in the window's own
proportion and says underneath which theme, which size and how many cards it is showing. An untouched toolbox writes nothing about the
arrangement at all, hiding every card is refused, and a card left off the menu is still
reachable with `--start`.

## Building and releasing

One entry point, and GitHub Actions calls the same file rather than restating the steps in
YAML — a workflow with its own list of steps is a second, silently diverging answer to what
a release is.

```powershell
.\script.ps1                              # commands are discovered from scripts\
.\script.ps1 <command> -Help
.\script.ps1 setup-dev-env -Build -Lint   # make a machine able to build
.\script.ps1 check-all                    # the gate; -InstallHook for pre-push
.\script.ps1 setup-signing                # release and debug certificates
.\script.ps1 bump-version -Bump patch     # rewrite VERSION, commit, tag
.\script.ps1 build-app -Sign              # freeze with PyInstaller
.\script.ps1 benchmark                    # time each -Optimize level, print a matrix
.\script.ps1 build-installer -Sign        # wrap it in NSIS
```

On macOS and Linux, `./script.sh` mirrors the same entry point (`docs/decisions/0008`, `docs/decisions/0009`):

```sh
./script.sh                               # discovers commands from scripts/mac/ or scripts/linux/
./script.sh setup-dev-env                 # one-shot setup: uv, .venv, ruff, PyInstaller, pre-push hook
./script.sh check-all                     # the macOS/Linux gate; --install-hook for pre-push
./script.sh build-app                     # freeze (ad-hoc signed on macOS; GLIBC check on Linux)
./script.sh benchmark                     # time startup across bytecode levels
./script.sh build-installer               # macOS: .pkg + .tar.gz; Linux: .tar.gz + .sha256 (+ --deb)
./script.sh verify-linux --start-docker   # macOS: verify the full Linux pipeline inside ubuntu:22.04 Docker
```

### The build number comes from the tags

It rises **globally**, across version names: `1.1.9+7` is followed by `1.2.0+8`, never
`1.2.0+1`. An installer compares that number, so a reset makes an upgrade look older than
what is installed. A number a tag has claimed is never handed out twice.

So a release has to be **tagged**. `bump-version` commits and tags but pushes nothing —
publishing is a decision, and a build tool that pushes on your behalf is one nobody can
rehearse.

### `-released` is what makes a build official

    v1.2.0+8              a debug build, published as a prerelease
    v1.2.0+8-released     the official release

One version can carry both, sharing one build number, because the number belongs to the
source. The suffix stays **last**: `Release.official` asks what a tag ends with, so
`v1.2.0-released+8` would read as a debug build.

### The release workflow publishes nothing by default

Dispatched by hand, with `tag` — the one input that decides whether anything leaves the
runner — **off**. A default run is a rehearsal: the gate, a real signed build, a real
installer kept as an artifact, and nothing tagged, pushed or published.

| Input | Default | What it does |
|---|---|---|
| `bump` | `patch` | which part to raise; `keep` takes a build number and leaves the name |
| `released` | off | adds `-released` and publishes as latest rather than a prerelease |
| `sign` | on | sign the artifacts; needs the three signing secrets |
| `tag` | **off** | commit, tag, push, publish |
| `installer` | on | also wrap the frozen app in the NSIS installer |
| `clean` | off | clear PyInstaller's cache first |

### Signing

Two certificates — a release identity and a debug one, so a test build is not an Unknown
Publisher either, without spending the trust the real signature has built.

| What | Where | Committed? |
|---|---|---|
| The private keys | `certs/*.pfx` | **no** |
| The password and both share links | `.dti_configs/signing.env` | **no** |
| Their checksums | `.dti_configs/*.pfx.sha256` | yes, deliberately |
| The publisher subject | `.dti_configs/share.env` | yes |

The checksums are the point: a `.pfx` arrives over a link from a machine nobody here
controls, and a same-named file is not the same file. The links are secrets because a
share link *is* the capability to fetch the file, and a committed link cannot be rotated —
see `docs/decisions/0003`. CI reads `DTI_CERT_PASSWORD`, `DTI_CERT_SHARE_URL` and
`DTI_DEBUG_CERT_SHARE_URL`. A missing certificate does not fail the build; it says the
artifacts are unsigned and carries on.

### Startup, and the build variants

`build-app` takes two levers, both exposed as release-workflow inputs:

```powershell
.\script.ps1 build-app -Optimize 2      # bytecode: 1 drops asserts, 2 also drops docstrings
.\script.ps1 build-app -Python 3.14     # freeze against a chosen CPython, fetched by uv
```

They exist to be **measured**, not assumed. `.\script.ps1 benchmark` builds each variant and
times the commands that start and exit, and `-UpdateReadme` writes the result into the
table below — so these numbers come from a real run rather than from someone's memory.

<!-- benchmark:start -->
`dti 0.5.0+40` on CPython 3.12.10, a GitHub runner, fastest of 9 interleaved rounds, in milliseconds.

| Build | Size MB | --version | list | doctor |
|---|---|---|---|---|
| `-O0` | 28.2 | 221 | 271 | 309 |

_Generated by `.\script.ps1 benchmark -UpdateReadme`; do not edit by hand._
<!-- benchmark:end -->

What actually mattered was neither lever. `cli.py` pulled `bootstrap` and `branding` at
module level, and `branding` imports `textual` for the theme — so `--version`, `list` and
`doctor` each paid ~700 ms to load a terminal framework none of them use, against a
documented promise that they stay fast and pipeable. Deferring those imports took frozen
`--version` from **863 ms to 251 ms**. Measure before reaching for a build flag.

### The installer

NSIS, per-user under `%LOCALAPPDATA%\Programs`, so it needs no administrator prompt. An
upgrade runs the old uninstaller first, because copying over a PyInstaller folder leaves
whatever the new build no longer ships on the import path.

**A debug build installs beside the release, not over it** — everything identifying an
install derives from `INSTALL_SLUG`:

| | release | debug |
|---|---|---|
| Directory | `…\Programs\dti` | `…\Programs\dti-debug` |
| Add/Remove entry | Developer Toolbox Inventory | … **(debug)** |
| Command | `dti` | `dti-debug` |

That is not tidiness: `UNINSTALL_KEY` was shared once, so installing a debug build ran the
*release* build's uninstaller and installed over its directory. The debug build also gets
its own executable name, because two `dti.exe` on PATH makes the command whichever
directory comes first — invisibly.

The store under `~/.dti` is **shared** between them, which is one reason no uninstaller
removes it; the other is that it holds work nobody should delete to tidy up.

**The PATH edit is not done in NSIS.** `NSIS_MAX_STRLEN` is 1024 and `ReadRegStr`
truncates *silently* at it — writing that back is the well-known way an installer destroys
somebody's PATH, and this machine's was already past the limit. `scripts/lib/path-entry.ps1`
does it through .NET, User scope only.

On macOS, `./script.sh build-installer` produces a per-user `.pkg` (`enable_currentUserHome`)
and a portable `.tar.gz` — installing under `~/Library/Application Support/dti` (or
`dti-debug`) with a symlink in `~/.local/bin` and a fenced PATH block in every detected shell
(`~/.profile`, `zsh`, `bash`, `ksh`/`mksh`, `csh`/`tcsh`, `fish`, `pwsh`, `nu`, `elvish`,
`xonsh`), requiring no administrator prompt and preserving release/debug isolation
(`docs/decisions/0008`). Ad-hoc signed macOS releases downloaded via `curl` and installed
with `installer -pkg <file>.pkg -target CurrentUserHomeDirectory` avoid browser Gatekeeper
quarantine automatically; each GitHub Release includes the copy-pasteable `curl` install
command for macOS and Linux.

On Linux, `./script.sh build-installer` produces a per-user `.tar.gz` (with bundled
`install.sh` / `uninstall.sh` targeting `~/.local/share/dti` or `dti-debug` and
`~/.local/bin`, configuring PATH for every detected shell), a `.sha256` checksum, and an
optional `.deb` (`--deb`, `docs/decisions/0009`).

### Updating itself

The app asks the release feed once at launch and says nothing unless the answer is useful.
If there is a newer build it downloads the installer and the header grows a badge —
`▲ 0.0.2+4 ready · Ctrl+U`. Pressing it asks once, shows what it is doing, closes the
toolbox and hands over.

The handover is the whole feature. On Windows, the installer runs the old uninstaller and
then `RMDir /r` over the directory holding the running `dti.exe`; on macOS and Linux, the
updater replaces the bundle directory under `~/Library/Application Support` or
`~/.local/share`. So on all three platforms it is started by a **third** process that waits
for this one to exit (`WindowsHandover` via Windows PowerShell 5.1 on Windows;
`MacOSHandover` via detached `/bin/sh` on macOS; `LinuxHandover` via detached `/bin/sh`
extracting `.tar.gz` atomically on Linux):

```powershell
powershell -ExecutionPolicy Bypass -File <script> -WaitPid <pid> -Installer <path>
```

A `.ps1` written to `%TEMP%` at runtime, so paths travel as arguments rather than as
program text, and it logs beside itself — removed on success, kept on failure. Started with
`CREATE_NO_WINDOW`, **never** `DETACHED_PROCESS`: detached means no console, and
`powershell.exe` is a console application, so it exits 0 having run nothing. Windows
PowerShell 5.1 rather than `pwsh`, the one place here that cannot assume a developer's
machine. `docs/decisions/0004`, and `docs/pitfalls.md` 6.1 and 6.4.

**An update has a line.** A debug installer cannot update a release install — it installs
beside it — so one is never offered to the other, whatever the channel says. The build
reads its line off the command it runs under.

It is on out of the box; `[updates] check_on_launch = false` stops the launch check, and
clearing the repository in Advanced stops both halves. **Check for Updates** is the card
that reports everything properly, and it can also run an installer you point it at, which
is how a build is tested before it is published.

### Release notes and atomic multi-platform publishing

The release workflow runs in three stages: `prepare` (on `ubuntu-22.04`, the only job that
fetches full tag history) validates inputs and signing secrets, checks the tag is free, and
stages the bumped `VERSION`, `pyproject.toml`, and `uv.lock`; `build-windows`, `build-macos`,
and `build-linux` then run in parallel on shallow checkouts and stage their built installers
(plus the updated benchmark table in `README.md`); finally, `publish` runs only after all
three platforms succeed, pushes the release commit and tag atomically (`git push --atomic`),
and executes a single `gh release create` with every asset attached at once. That halves
release wall-clock time, avoids burning version numbers or pushing commits on partial
failure, and works with GitHub's Immutable Releases (where uploading additional assets after
creation fails with HTTP 422).

`POST /releases/generate-notes` returns the changelog GitHub builds from the commits and
pull requests since the last release, and `publish` composes the body itself: per-platform
install notes for Windows, macOS, and Linux, then a rule, then the generated changelog.

Composed here rather than by passing `--generate-notes` to `gh release create`, because
that flag generates the title *and* body and what happens to a `--notes` given alongside it
is undocumented. A failure to generate is not a failure to release: the body falls back to
the four lines.

### CI

The **download** caches — `uv`'s, `pip`'s, and PyInstaller's — never the virtualenv: a
restored package cache cannot make a run wrong, while a `.venv` carrying an interpreter the
runner has since upgraded fails on a cache *hit* and passes on a miss. Cache paths are asked
for (`uv cache dir`, `pip cache dir`), combined into one `actions/cache` step per job, and
caching is never why a run fails.

`.github/dependabot.yml` opens the pull requests; `./script.ps1 check-actions` runs weekly on
`ubuntu-22.04` and **fails** when an action has moved on. Both, because a version check whose
only output is a pull request has no way to say it has stopped running. It used to be a
third-party container action, which is exactly how it failed — `docs/pitfalls.md` 8.1.

## Template packs

Each stack under `templates/<stack>/` is two files: `behavior.py`, the editable hooks
(`scaffold_new_project`, `scaffold_controller`, `build`) and the only file meant to change
per stack; and `pack.py`, a thin adapter implementing `TemplatePack`.

`templates/python/` is the reference for writing a tree file by file;
`templates/react_native/` for cloning one — it shallow-clones the structure repository and
deletes the clone's `.git`, previewed and confirmed before anything touches disk.

To add a stack: copy `templates/_skeleton/`, set `STACK_NAME`, fill in the three functions,
register it in `bootstrap.py`, and add line art in `presentation/icons.py`. See CLAUDE.md.

## Growth path

Flutter and React are wired in as "not available yet" placeholders; the next useful slice is
real tooling calls behind the existing ports.

`textual` is the only third-party dependency. If a stack ever needs another, add it
deliberately and put it behind a port.

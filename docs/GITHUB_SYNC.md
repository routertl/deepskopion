# GitHub Synchronization

The public GitHub repository is generated from the project's private development repository. Each export is one
commit; changes accepted on GitHub return to the development repository and reach GitHub again with the next export.

---

## Export model

GitHub is populated from a fresh tree of released files, not from a rewrite of the development history:

- Each export starts from a scrubbed working tree that holds only released files. The export drop list in
  `tools/public_artifact_hygiene.py` excludes internal documentation, automation configuration and private modules.
- Each export commit carries `Source-Commit` and `Source-Date` lines naming the development commit it was made from.

---

## Outbound sync (development repository → GitHub)

1. The export script (`tools/export_github.py`) runs from a separate checkout at the source commit, into a clone of
   the public repository:
   ```bash
   git worktree add --detach /path/to/export-worktree <source-sha>
   cd /path/to/export-worktree
   python3 tools/export_github.py --dest /path/to/github/repo --sha <source-sha>
   ```
   The hygiene gate that judges an export is the one the source commit ships. From a checkout at any other commit,
   or one with tracked changes, the script stops before it writes anything to `--dest`.
2. The script runs these stages:
   - Tracked file export: the tracked files of the source commit.
   - Drop list exclusion: internal documentation, automation configuration and private modules are left out.
   - Host path regeneration: host-specific paths in generation reports are rewritten, and large binary overlays are
     checked against their pointer specifications.
   - Hygiene gate: `tools/public_artifact_hygiene.py --export-gate`. A secret, credential, internal reference or
     developer path stops the export before any commit is created.
   - Provenance: one commit on the destination branch with `Source-Commit` and `Source-Date` lines.
3. The commit is pushed to GitHub.

## Inbound sync (GitHub → development repository)

1. Issues and pull requests are submitted on GitHub following `CONTRIBUTING.md`.
2. Maintainers review a pull request against the protocol contracts and the architecture.
3. The pull request branch is fetched into the development repository:
   ```bash
   git fetch github pull/<PR_ID>/head:pr-<PR_ID>
   git checkout pr-<PR_ID>
   ```
4. Gateware and software changes are checked on the FPGA boards, and the regression suites run.
5. When both pass, the change is merged into the development repository.
6. The next outbound export carries the merged change to GitHub, with its provenance lines.

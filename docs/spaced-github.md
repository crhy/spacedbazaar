# Spaced GitHub Flatpak repository

SpacedBazaar treats GitHub releases as an input to a curated Flatpak remote,
not as an application repository by themselves. The resulting remote is named
`spaced-github` and uses these permanent public URLs:

- Descriptor: `https://crhy.github.io/spacedbazaar/spaced-github.flatpakrepo`
- OSTree repository: `https://crhy.github.io/spacedbazaar/flatpak-repo/`

The source catalog is [`catalog/crhy-flatpaks.json`](../catalog/crhy-flatpaks.json).
It records each expected application ID, repository, runtime, branch, supported
architecture, and release-asset pattern. The generated repository contains
AppStream metadata, so SpacedBazaar and other Flatpak stores can search it in
the same way they search Flathub.

## Trust and discovery policy

GitHub does not provide a global release-asset search API. Code search is not a
substitute: it searches source files rather than binary release assets, only
considers default branches and files below its size limit, and caps the result
and repository scope. See GitHub's
[REST search limits](https://docs.github.com/en/rest/search/search) and
[release API](https://docs.github.com/en/rest/releases/releases#get-the-latest-release).

Consequently, SpacedBazaar does not claim that it can find every Flatpak on
GitHub. It follows two separate policies:

1. `spaced-github` is curated and verified. Catalogued `crhy` release assets may
   be imported only after every validation below succeeds.
2. A future general GitHub search provider must label results as unverified,
   require an explicit per-bundle confirmation, and never install a result
   automatically. A `.flatpak` filename or MIME type is not evidence of trust.

The repository builder verifies, in order:

1. Normally, GitHub's `releases/latest` response is neither a draft nor a
   prerelease. An explicitly reviewed `release_pin` instead requests that exact
   tag and requires a matching SHA-256 for every architecture; this can select
   an approved prerelease. Drafts remain forbidden in both cases.
2. Exactly one asset matches the catalog's architecture-specific pattern.
3. The asset is fully uploaded and has a GitHub-provided SHA-256 digest.
4. The complete download matches both the advertised size and digest.
5. Importing the bundle succeeds with the installed, security-patched OSTree.
6. The bundle exports exactly the expected app ID, architecture, branch,
   runtime, and AppStream component.
7. Every app has reviewed PNG screenshots; HTTPS downloads match their pinned
   SHA-256 and expected image format. The images are hosted with the repository.
   Screenshots hosted with this repository are pinned to an exact commit: that
   commit must exist here, the file must be present under `screenshots/` in it,
   and its bytes must still hash to the recorded digest. This is checked before
   anything is staged, imported or signed, so a pin the repository cannot serve
   fails the build instead of publishing a broken tile.
8. Publication is signed, including both AppStream metadata generations after
   inserting screenshots. Unsigned builds are for local verification only.

GitHub release assets remain mutable unless the release is made immutable. The
GitHub digest protects a particular download, but repository GPG signing is the
publisher trust boundary presented to users.

## Peer mirrors supply bytes, never authority

The signed catalog is the only authority. `catalog/crhy-flatpaks.json` ships
`"peers": []` and `policy.peer_fetch: "off"`, so today's installs fetch from the
signed origin exactly as before. The schema keeps `peer_fetch` at `"off"` and
declares each peer entry with `name`, an HTTPS-only `base_url` template that must
contain the `{filename}` placeholder, and `allow_for_arches`; unknown keys are still
refused, so opting in later is a deliberate catalog and schema change, not a
loosening.

When an operator opts in for one run with `--peer-mirror NAME=URL`:

1. Candidate URLs are tried peer-first, signed-origin-last. The order is about
   availability only; it never changes who decides what is acceptable.
2. Every candidate streams into a bounded partial file: at most the advertised
   size plus 64 KiB, so a hostile peer cannot fill the cache.
3. A candidate is kept only if it matches the origin-published size and SHA-256
   (`release_pin.asset_sha256` and the GitHub asset digest). A peer's own digest
   is never read and cannot override the catalog.
4. On any mismatch the partial is deleted and `rejected peer <name>: SHA-256
   <got>/<want>` is recorded in `<cache-dir>/provenance.json` and repeated in the
   failure message; then the next candidate is tried.
5. If every peer fails, the signed origin is fetched exactly as before. If the
   origin also fails, the command exits with an error and nothing unverified is
   installed or imported.

The build report names the source that served each asset (`origin`, a peer name,
or `cache` for verified cached bytes), and the run prints the peers it will consult
or `peers: none (origin only)`. A peer is never a mirror of authority: it may
shorten the trip, never the verification. Chunked or torrent transport, verifying
peer-supplied repository signatures, and the application consuming this path are
not implemented, and peers are not enabled by default; see crhy/spacedbazaar#9 and
the design rules in crhy/spaced#9 and crhy/spacedupdate#2.

## Curation review queue

Curation scales by putting evidence in front of a person, not by trusting a
filename. `candidates` reads the same deterministic GitHub API fixtures that
`resolve` and `build` accept, runs the existing guards over every fixture, and
reports what a maintainer should look at next:

```sh
python3 scripts/spaced_github_repo.py candidates \
  --release-metadata-dir build/release-fixtures \
  --output build/candidates.json
```

Use `--output -` to print the report instead of writing a file. The report is
`{"generated_by": "spaced_github_repo candidates", "candidates": [...]}`, sorted by
repository, one entry per fixture, each carrying `repository`, `app_id`, `asset`,
`arch`, `digest`, `state`, `reason`, and the `descriptor_url` of the remote the
application would land in. `state` is one of:

- `already-catalogued`: the curated catalog already publishes that repository, so
  it needs no review.
- `reviewable`: exactly one `.flatpak` asset, a reverse-DNS application ID, a
  supported architecture named in the asset name, a GitHub-published SHA-256,
  a stable (neither draft nor prerelease) release, and a download URL inside that
  repository's own release path.
- `rejected`: one guard failed. `reason` begins with a stable code -
  `rejected-repository`, `malformed-release-fixture`,
  `exactly-one-flatpak-asset`, `invalid-app-id`,
  `unsupported-architecture`, `missing-github-sha256-digest`,
  `release-not-stable`, `asset-not-fully-uploaded`,
  `asset-size-invalid`, `asset-id-invalid`,
  `asset-download-url-not-https`, or `asset-download-url-outside-release` -
  followed by the guard's message.

For a candidate the application ID and architecture are read from the asset name,
so a bundle intended for review is expected to be named
`<reverse-DNS-id>-<version>-<arch>.flatpak`; catalogued repositories keep the ID
from the catalog. The report contains no install, download, or command field:
in line with `unverified_github_assets: never-install-automatically`, a candidate
becomes publishable only after a human reviews the bundle and adds it to
[`catalog/crhy-flatpaks.json`](../catalog/crhy-flatpaks.json). End-user voting and
the CoinKitty reputation signal are the offline vote ledger's job now
(`scripts/spacedbazaar_votes.py`, documented in [overview](overview.md#community-
voting)); the queue itself neither scores nor ranks applications.

## Current catalog status

| Application | Published architectures | Status |
| --- | --- | --- |
| SpacedBazaar | `x86_64` | Publishable; pinned to `v0.1.14` |
| Cards With Cats | `x86_64` | Publishable |
| Brutal Chess | `x86_64` | Publishable |
| Voxa | `x86_64` | Publishable; follows the latest stable release; replaces `io.github.crhy.voice2textai` |
| rhYciv | `x86_64` | Publishable |

Retired application IDs are not published as current apps. When a replacement
entry declares `replaces`, the repository builder creates
`flatpak build-commit-from` commands that mark the retired refs as end-of-life
and rebase `app/<retired-id>/<arch>/<branch>` to the replacement ID.

Every current application release exports matching AppStream metadata and a
non-empty icon, imports with patched OSTree, and is eligible for the signed
repository. A future blocked application remains in the normalized catalog
with a reason; it is never silently omitted or published until repaired.

## Build and test locally

The verifier uses only Python's standard library plus `flatpak`, `ostree`, and
`gpg`:

```sh
python3 scripts/spaced_github_repo.py validate
python3 -m unittest discover -s tests -v

python3 scripts/spaced_github_repo.py build \
  --output-dir build/spaced-github-pages \
  --cache-dir build/spaced-github-cache \
  --no-static-deltas
```

An unsigned local build writes `X-Spaced-Publishable=false` into its generated
descriptor. This makes the distinction visible in build artifacts. It is not
permission to publish an unsigned remote.

For a signed local release build:

```sh
python3 scripts/spaced_github_repo.py build \
  --output-dir build/spaced-github-pages \
  --cache-dir build/spaced-github-cache \
  --gpg-sign KEY_FINGERPRINT \
  --gpg-homedir /secure/path/to/gnupg \
  --require-signing
```

Use a new, empty output directory for every build. The command will not erase
an existing directory.

## GitHub Pages publication and signing

`.github/workflows/publish-spaced-github-repo.yml` runs deterministic tests on
pull requests and builds an unsigned verification artifact. Builds from
`main`, scheduled refreshes, and `main` workflow dispatches must be signed
before the Pages artifact can be uploaded.

Configure these encrypted repository Actions secrets before enabling Pages
publication:

- `SPACED_FLATPAK_GPG_SIGNING_KEY`: the full signing-key fingerprint.
- `SPACED_FLATPAK_GPG_PRIVATE_KEY_B64`: a base64 encoding of the exported
  private release key.

Never commit the private key, write it to workflow output, or place it in a
release asset. Restrict the key to repository signing, store its offline backup
separately, and rotate it through a reviewed catalog/repository migration. The
workflow intentionally fails when either secret is absent. GitHub Pages must
use **GitHub Actions** as its deployment source.

## Configure the client remote

After the first signed Pages deployment, configure the user remote with:

```sh
scripts/configure-spaced-github-remote.sh --user
```

The generated
`io.github.crhy.SpacedBazaar.flatpakref` is the preferred direct-install link.
It names `spaced-github` as the suggested origin, includes the repository's
public signing key, and names Flathub as the runtime source. SpacedBazaar's
0.2.0 GitHub release bundles are also created with both
`--repo-url=https://crhy.github.io/spacedbazaar/flatpak-repo/` and
`--runtime-repo=https://flathub.org/repo/flathub.flatpakrepo`, so a bundle
install does not strand the application on an unupdateable release asset.

The helper imports the signed descriptor and assigns priority `10`, higher than
Flatpak's default priority `1`. SpacedBazaar also gives `spaced-github` entries
a larger usefulness boost than duplicate Flathub entries. Flathub remains
enabled because it supplies the external GNOME and Freedesktop runtimes and the
broader application catalog.

Spaced Linux images should place the signed descriptor in
`/usr/share/flatpak/remotes.d/spaced-github.flatpakrepo` or run the helper during
image construction. Do not disable GPG verification to work around an initial
deployment or key problem.

## Release checklist

For each new CRHY application release:

1. Build with a currently supported Flatpak runtime and patched OSTree.
2. Export valid AppStream metainfo whose `<id>` exactly matches the Flatpak ID.
3. Use the catalogued branch consistently (`stable` or `master`).
4. For every supported architecture, attach exactly one matching `.flatpak`.
5. Build bundle deltas with bounded chunks; confirm a current patched Flatpak
   can import the bundle before publishing it.
6. Publish a stable release, or add an exact reviewed tag/SHA pin for a testing
   release. Never publish a draft. Keep asset bytes immutable after verification;
   a changed digest at a pinned tag intentionally stops catalog publication.
7. Run this repository workflow and review `build-report.json` before deploy.

These checks prevent filename drift, wrong-architecture bundles, ID changes,
missing store metadata, mutable-download surprises, and unsafe static deltas
from breaking every installed Spaced Linux system at once.

To promote a pinned app, verify the replacement bundle and update its tag,
asset pattern, and architecture digests together, or remove the pin to resume
following stable releases. A version-specific asset pattern avoids ambiguity
when CI also attaches an unversioned bundle to the same release. Changing this
Flatpak catalog does not opt the native OS into a testing APT suite.

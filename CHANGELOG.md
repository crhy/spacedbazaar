# Changelog

## Unreleased

- Added `scripts/spacedbazaar_votes.py`: an offline, hash-chained end-user vote
  ledger for the curated catalog (spacedbazaar#10). One vote per identity per
  app, CoinKitty stake tiers scale vote weight (a reputation signal, not
  pay-to-rank), maintainer keys can reinstate rejected votes via `appeal`, and
  `ranking` prints a deterministic, auditable ranking. The ledger stores only
  identity, app id, stake tier, timestamp, and verdict; installs and the
  curated remote work the same with zero votes.
- The signed app catalog now lists both rhYciv captures: the original
  "create or load an empire" main-menu shot and the current main menu captured
  2026-09, pinned to the commit that already carries that file (#17).
- Every screenshot this repository hosts for itself is verified before
  publication: the pinned commit must exist here, the path must live under
  `screenshots/` and be present in that commit, the pin must name an exact
  commit SHA rather than a moving ref, and the bytes at that commit must still
  hash to the recorded SHA-256. A pin the repository cannot serve now stops the
  build before anything is staged, imported or signed, instead of shipping a
  broken tile to every installed Spaced Linux system (#17).
- New captures of the running game still need a desktop session, so that half
  of #17 remains open.
- The catalog tool can now fetch a catalogued release asset through an opted-in
  peer mirror (`--peer-mirror NAME=URL`): peers may supply bytes, the signed
  catalog still supplies authority, every candidate must match the origin-published
  size and SHA-256 before it is kept, rejections are recorded and the signed origin
  is always tried last, and the shipped catalog keeps `policy.peer_fetch: "off"`
  with `"peers": []` so today's installs are unchanged.
- The bundled runtime moved to current upstream releases: ostree `v2026.4` →
  `v2026.7` and polkit `127` → `128`. Both halves of every pinned source are
  now reviewed in `catalog/flatpak-pins.json`, and `scripts/check-flatpak-pins.py`
  prints a table and fails when a pin is half-moved, a new tag left with the
  old commit or the reverse, so a dependency update can no longer land halfway.

- Curation review queue (crhy/spacedbazaar#10): `scripts/spaced_github_repo.py
  candidates` classifies every GitHub release fixture as `already-catalogued`,
  `reviewable` or `rejected` with a stable reason code, so curation scales by
  showing a human the evidence instead of trusting a `.flatpak` filename. The
  report carries no install, download, or command field: the tool never installs
  what nobody reviewed, matching the catalog policy
  `unverified_github_assets: never-install-automatically`. End-user voting and
  the CoinKitty reputation signal now live in the vote ledger above; the queue
  itself neither scores nor ranks applications.

### Screenshots: at least half of what SpacedBazaar publishes is dark (#15)

crhy/spacedbazaar#15 asked for "at LEAST a 50/50 mix of dark mode, since we are
a dark mode by default OS". The published set is now measured instead of
eyeballed: `scripts/check-screenshot-mix.py` reads the README gallery and the
`<image>` pins in `data/io.github.crhy.SpacedBazaar.metainfo.xml.in`, decodes
each PNG with `scripts/png_luminance.py` (standard library only, no PIL
dependency), and fails when fewer than half of the captures fall below a mean
Rec.709 luminance of 0.50.

Measured before, README gallery plus the Flathub pin: 4 of 8 dark.

| screenshot | mean luminance | counts as | published in |
| --- | --- | --- | --- |
| `spaced-bazaar-explore-2026-09.png` | 0.195 | dark | README |
| `search.png` | 0.719 | light | README |
| `categories.png` | 0.363 | dark | README |
| `library.png` | 0.873 | light | README |
| `flathub.png` | 0.840 | light | README |
| `bazaar-light.png` | 0.843 | light | README |
| `bazaar-dark.png` | 0.291 | dark | README |
| `spaced-bazaar-explore-dark-9.26.1.png` | 0.280 | dark | metainfo |

Measured after, the re-curated gallery: 5 of 7 dark (71%).

| screenshot | mean luminance | counts as | published in |
| --- | --- | --- | --- |
| `spaced-bazaar-explore-2026-09.png` | 0.195 | dark | README |
| `spaced-bazaar-search-dark-9.26.1.png` | 0.232 | dark | README |
| `categories.png` | 0.363 | dark | README |
| `spaced-bazaar-explore-dark-9.26.1.png` | 0.280 | dark | README + metainfo |
| `bazaar-dark.png` | 0.291 | dark | README |
| `library.png` | 0.873 | light | README |
| `flathub.png` | 0.840 | light | README |

`search.png` became `spaced-bazaar-search-dark-9.26.1.png`, the dark 9.26.1
catalog capture joined the gallery next to the September one, and `bazaar-light.png`
left the gallery; `library.png` and `flathub.png` stay because no dark capture of
those views is committed yet. No screenshot was recoloured, the Flathub pin
commit is unchanged, and the signed app catalog is untouched: measured over
`catalog/crhy-flatpaks.json` it was already 6 of 9 dark.

## 0.1.16 (2026-11-26)

- Bazaar now scores the three ways an application can be installed - apt,
  Flatpak and AppImage - and offers the best one, with the reason shown next
  to the application's title and the other builds listed side by side on the
  app page. The advice is curated data (`format-advice.json`, installed with
  the app), scored against version freshness, sandboxing and what is already
  installed; a user's explicit choice always wins. apt and AppImage are
  labelled plainly as not sandboxed, and the page's Install button installs
  the recommended build, naming it ("Install AppImage").
- An AppImage is found from the upstream project's own GitHub releases
  (`*x86_64*.AppImage`, stable releases before pre-releases) and is
  **required** to carry a published SHA256 (`<asset>-SHA256.txt` or
  `SHA256SUMS`): if the downloaded bytes do not match that digest, the
  download is refused and nothing is written. A verified AppImage installs to
  `~/Applications/` with its own `.desktop` entry and icon, and uninstalls by
  removing exactly those files.
- The app page now leads with a "Recommended for you" card: one rounded,
  accent-bordered card holding the "Recommended for you" title, a format
  badge pill (icon plus "AppImage", "Flatpak" or "System package"), the
  version and size when known, and one plain-word reason. The page's own
  Install button names the recommended build ("Install AppImage") and
  installs it; there is no second Install button on the card. A compact
  "Other ways to install" row under the card lists the other builds only
  (version, size, sandboxed or not, short reason), each with its own
  Install button; apt is not listed, since Bazaar cannot install system
  packages. An app already installed in another format says so on the card
  and recommends nothing new. The Library lists
  AppImages installed by Bazaar and removes exactly their files. The
  "installed" signal now outweighs a newer version elsewhere, a newer
  version ignores a packaging-suffix-only difference ("1.1.4" equals
  "1.1.4-1"), sandboxing only breaks a version tie, and the smaller
  download breaks the last tie.
- Seeded advice: FreeCAD is offered as the AppImage, because it "Runs best
  on Spaced. The Flatpak version freezes on this desktop." The
  Flatpak remains available as an explicit choice.

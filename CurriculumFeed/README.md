# Shared curriculum update feed

This branch publishes Australian Curriculum v9.0, Foundation–Year 6 updates for
Constellation. Publishing is controlled by this repository's
GitHub access. Add team collaborators later in repository Settings → Collaborators.
The feed and its release archive are public; only curriculum JSON and the landing page are included in the website artifact.
Publishing tools and the guide are public in this dedicated feed repository.

## Connect a device

Use the [direct HTTPS feed](https://rinenstudio.github.io/constellation-curriculum/au-primary-v9/catalog.json)
recorded in `deployment.json`. In the app, open Teaching
Setup → Manage Curriculum Packs → Curriculum Delivery and Maintenance, enter the
feed URL and choose **Check Catalog Updates**. Review and apply the catalog, then
review and install individual packs. Use the same URL on every device; source URLs
are pinned after acceptance. A previously accepted bundled `au-primary-v9` catalog
can be connected to this feed.

Updates are checked manually. No login or GitHub token is needed to download the
feed. Failed checks preserve the device's offline catalog. Publishing never changes
existing lesson mappings or a class's selected curriculum version automatically.

## Publish an update

1. Check and accept the latest shared feed in the app before preparing an update.
2. Correct the relevant pack as a **new version**, or record a withdrawal or
   supersession. Use maintenance type **Publishing team** and the exact owner
   **App curriculum publishing team**. New versions need a real reviewer and date.
3. Choose **Export a Maintained Catalog** and start from the accepted
   `au-primary-v9` catalog. Keep catalog ID and publisher unchanged and increase the
   catalog revision by **one**. Review and export the JSON. Reviewer/owner names
   and all exported content will be public.
4. Clone this repository, check out `main`, pull its latest version and
   create a working branch. Stage the exported catalog:

   ```sh
   git switch main
   git pull --ff-only
   git switch -c curriculum/update-r2
   python3 CurriculumFeed/tools/feed.py stage /path/to/export.json
   python3 -m unittest discover -s CurriculumFeed/tools -p 'test_*.py' -v
   python3 CurriculumFeed/tools/feed.py validate
   ```

5. Commit the new file under `CurriculumFeed/releases/`, push the working branch,
   and open a pull request **targeting `main`**.
   Review its content and merge once **Validate curriculum feed** passes.
6. Watch **Publish curriculum feed** in Actions. A successful deployment updates
   the stable feed URL and adds the numbered release to the archive. Confirm the
   revision on the feed's landing page and check it from the app.

For a browser-only update, upload the exported JSON into `CurriculumFeed/releases/`
using the next ten-digit filename (revision 2 is `0000000002.json`) on a new branch.
Open a pull request targeting `main`; the same validator runs before
merge. Never edit an existing release file.

## Publication rules

- `releases/0000000001.json` is the exact bundled source-derived candidate,
  protected by a fixed SHA-256. All 31 initial packs await human publisher review.
  The app requires a named local review before installing an unreviewed version.
- Published documents and archived releases are immutable. Corrections and
  publisher-review metadata require a new pack version; do not retrofit approval
  onto the old version. Local review records alone are not publisher reviews.
- Every catalog retains all earlier pack documents. A higher revision can change
  publication notices and add reviewed versions, but cannot revive a withdrawn
  pack or point a replacement at another framework or an unavailable version.
- The source app's limits apply: 64 packs, 5,000 outcomes and 8 MiB per catalog;
  500 outcomes and 512 KiB per pack. History counts toward these limits. Plan a
  new catalog migration before reaching capacity; never delete history to fit.
- Input rejects unknown fields, duplicate keys, invalid dates, duplicate codes,
  credentials in source URLs, changed catalog identities and skipped revisions.
- The action compares archived files with the prior Git commit. Build output is
  an explicit allowlist: landing page, status manifest, current catalog and release
  JSON files. It never publishes a repository directory wholesale.
- Publishing uses GitHub's temporary workflow token and deployment identity.
  There are no stored publishing secrets or credentials in the app or feed.

## Recover from a bad update

Do not roll back the stable URL to an earlier revision: clients reject older
revisions. Publish the **next** revision with a withdrawal notice for a bad pack
and, if available, a reviewed replacement under a new pack version. Keep all
published history. An invalid update fails before deployment and the live feed
stays on its previous release. If a deployment infrastructure error occurs,
re-run that failed workflow once corrected; do not change archived content.

## Ownership and review

The current GitHub owner can publish. Repository administrators can grant team
access later; no new collaborators were invited during setup. Named content
reviews are supplied assertions, not verified professional credentials.
Transport uses HTTPS; catalogs are not cryptographically publisher-signed.

The `main` branch requires a pull request, an up-to-date branch and the successful
**Validate curriculum feed** check from GitHub Actions, including for administrators.
Force pushes and branch deletion are blocked. The deployment environment permits
only `main`. With one maintainer, a second GitHub approval is not required; the owner
can review and merge a checked pull request. Add an independent approval requirement
in branch protection when a second team reviewer is available.

The feed identity intentionally retains the bundled publisher string to keep
existing devices compatible. Rinen Studio controls delivery through this repository.
The initial catalog contains content descriptions, not achievement standards,
elaborations or general-capability narratives. Attribution, source access date and
ACARA's lack of endorsement remain in every source-derived pack.

## Operations

- `python3 CurriculumFeed/tools/feed.py validate` validates the full release chain.
- `python3 CurriculumFeed/tools/feed.py build /new/output/folder` builds a clean
  static artifact. The output folder must not already exist.
- `status.json` lists release SHA-256 digests and the current revision. It is
  operational metadata, not an extra file required by the app.
- GitHub Pages has normal CDN caching; allow a short propagation interval after
  deployment. Users should always save the stable catalog URL, not an archive URL.
- GitHub documentation: [custom Pages workflows](https://docs.github.com/en/pages/getting-started-with-github-pages/using-custom-workflows-with-github-pages).

This repository contains feed releases and publishing tools only. Application
source is maintained separately. No additional collaborators were invited during setup.

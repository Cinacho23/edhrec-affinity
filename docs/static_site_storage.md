# Deploying the site with Google sign-in

The frontend and its data use the same origin. Cloudflare Access handles Google
sign-in. The site Worker validates the signed Access application token and checks
the approved email before it serves HTML, bundles, images, or JSON. The data
Worker is reachable by the site Worker through its Cloudflare service binding.

## First deployment

1. In the Cloudflare account that hosts the existing data Worker, enable Zero
   Trust and keep the existing GitHub Actions secrets, `CLOUDFLARE_ACCOUNT_ID`
   and `CLOUDFLARE_API_TOKEN`. The deployment token needs permission to create
   and update the two Workers. [Cloudflare GitHub Actions setup](https://developers.cloudflare.com/workers/ci-cd/external-cicd/github-actions/)
2. Run **Deploy the protected website** on `main`. It creates
   `edhrec-affinity-private-data` and `edhrec-affinity`. The new site denies
   requests while the Access setup is incomplete.
3. In Google Cloud, create an External OAuth web application for this project.
   Use `https://<team>.cloudflareaccess.com` as its authorized JavaScript origin
   and `https://<team>.cloudflareaccess.com/cdn-cgi/access/callback` as its
   redirect URI. If the Google app is in Testing, add the approved Gmail
   account as a test user. Add the client ID and secret in **Zero Trust →
   Integrations → Identity providers → Google** and test the provider there.
   [Cloudflare Google integration](https://developers.cloudflare.com/cloudflare-one/integrations/identity-providers/google/)
4. In **Workers & Pages → edhrec-affinity → Access**, protect **All traffic**.
   In the Access application's **Login methods**, select Google as the only
   provider. Configure one **Allow** policy with **Include → Emails** and the
   exact approved Gmail address. Set the **Require → Login Methods** rule to
   that Google provider and remove any additional allow or bypass policies for
   this app. [Worker Access setup](https://developers.cloudflare.com/workers/configuration/cloudflare-access/)
5. In the `edhrec-affinity` Worker's **Settings → Variables and Secrets**, add
   these text values. The deploy configuration preserves them on later runs.

   | Variable | Value |
   | --- | --- |
   | `CF_ACCESS_TEAM_DOMAIN` | `https://<team>.cloudflareaccess.com` |
   | `CF_ACCESS_AUD` | The application's Audience (AUD) tag in Zero Trust |
   | `CF_ACCESS_ALLOWED_EMAIL` | The same approved Gmail address used in the Access policy |

6. Open the new site in a fresh browser session. Check that the homepage, an
   app asset and `/data/latest/site_manifest.json.br` all require access.
   Confirm the approved Google account loads the frontend and data. Try a
   different Google account in a separate session and confirm it is denied.
7. In the repository's **Settings → Pages**, disable the old publishing
   source, then verify the former public URL and its JSON paths are unavailable.
   On the legacy `edhrec-affinity-data` Worker, disable both the `workers.dev`
   URL and Version URLs. Verify a known old version URL is also unavailable.
   [Disable GitHub Pages publication](https://docs.github.com/en/pages/getting-started-with-github-pages/deleting-a-github-pages-site)
   · [Disable Cloudflare Version URLs](https://developers.cloudflare.com/workers/versions-and-deployments/version-urls/#enable-or-disable-version-urls)

The site URL for the current Cloudflare account is
[edhrec-affinity.antoniocinottiballa.workers.dev](https://edhrec-affinity.antoniocinottiballa.workers.dev/).
The SSO restriction applies to this website. The GitHub repository, existing
Actions artifacts, and copies downloaded while the site was public have their
own access and retention.

## Publication and recovery

Pushes to `main`, collector dispatches, and the weekly workflow use the same
site publisher. **Deploy frontend with the live data snapshot** updates the UI
while using the current private data Worker. For a data rollback, select the
previous deployment of `edhrec-affinity-private-data` in Cloudflare. Check the
signed-in site manifest's `data_build_id` and the corresponding
`site-collector-inputs` Actions artifact when reviewing the rollback.

The data publisher compresses and verifies the exported JSON with the existing
Brotli packer and checks the Workers Free limits of 20,000 assets and 25 MiB
per asset. Logical index and manifest paths still use `.json`. The browser reads
the `.json.br` copies through its existing decoder. Build report projection
keeps the package models, deck lists, and coverage fields used by the app.
[Workers Static Assets limits](https://developers.cloudflare.com/workers/platform/limits/#static-assets)

Collector jobs restore the commander index and matching manifest from one
`site-collector-inputs` Actions artifact. For the explicit expired-checkpoint
recovery that reads from the deployed site, provide its current `data_build_id`
and set `EDHREC_SITE_ACCESS_TOKEN` to a short-lived application token obtained by
signing into the new site with `cloudflared access token --app=<site-url>`.
Use an Actions secret for the token and remove it after the run.

For local Vite development, install `cloudflared` and run `npm run data:download`
from `frontend`. It opens a Google sign-in when an Access session is needed. The
downloader also accepts `--base-url` for older or locally hosted data exports.
[Cloudflare Access CLI authentication](https://developers.cloudflare.com/cloudflare-one/tutorials/cli/)

The **Audit saved Pages payload size** workflow can still inspect historical
GitHub Pages artifacts.

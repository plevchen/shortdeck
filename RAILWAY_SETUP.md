# Deploy PokerChips on Railway Free

## 1. Apply these files to your existing shortdeck project

Copy the contents of the ZIP into your project root, preserving paths. Do not replace the project with an empty directory. The source export omits the large third-party JS files; keep your existing `game/static/game/{tailwind,htmx,sortable,plotly}.js` files. Keep your existing local SQLite database and CSV exports. If you already have a `.gitignore`, merge the entries instead of losing your rules.

In your local virtual environment:

```sh
python -m pip install -r requirements.txt
python manage.py migrate
python manage.py test game
python manage.py runserver
```

The local development server works without login as before (only use it on localhost). To test the login and heartbeat locally, stop runserver and run:

```sh
python manage.py createsuperuser
POKER_REQUIRE_LOGIN=1 POKER_KEEPALIVE_ENABLED=1 python manage.py runserver
```

A local user is independent of the Railway user. The test runner uses a temporary CSV directory. Django auth/session migrations add tables to the existing database; no existing game rows are changed and no new game migration is needed. Back up your existing SQLite file first, ideally with the server stopped.

## 2. Private GitHub repository

Create an empty private repo named `shortdeck` without README, license or gitignore if creating from an existing local directory. In the project root, if not yet initialized:

```sh
git init
git add .
git status --short
```

Check the staged list carefully. It must not include the SQLite DB, game_history, secrets, virtual environment, exported source dumps or private data. If a file is already tracked, .gitignore does not untrack it; remove it from the index and check previous history before pushing. The four vendor JS files must be included.

```sh
git commit -m "Prepare PokerChips for Railway deployment"
git branch -M main
git remote add origin <YOUR-PRIVATE-GITHUB-REPO-URL>
git push -u origin main
```

If the repo already has Git history or a remote, inspect `git remote -v` and use the existing correct remote instead. Do not push to PhysOlymp.

## 3. Railway dashboard

Create one project and one service from the private GitHub repo (choose only this repository in GitHub App installation). Prefer an empty service connected to the repo so you can configure its settings before deployment. No database service is required. If Railway starts a build prematurely it will fail closed until the required variables and volume are present.

Attach a volume to the Django service with mount path `/data`. Do not manually set `RAILWAY_VOLUME_MOUNT_PATH`; Railway supplies it. Generate a public Railway HTTPS domain under service Settings > Networking > Public Networking. Keep one replica only and do not enable TCP proxy.

Add these variables under the service's Variables tab (not in Git):

- `DJANGO_ENV`: `production` (also detected automatically on Railway).
- `DJANGO_SECRET_KEY`: generate locally with `python -c "import secrets; print(secrets.token_urlsafe(64))"`. Keep this stable across deployments.
- `POKER_USERNAME`: choose a username, e.g. `poker`.
- `POKER_PASSWORD`: generate a strong unique password in your password manager (at least 16 characters). Used only to create the operator account on first startup; it is hashed in SQLite. Do not share it or commit it.

The app uses `RAILWAY_PUBLIC_DOMAIN` automatically to configure allowed hosts and CSRF. If the variable is not available, set `DJANGO_ALLOWED_HOSTS` to the exact generated hostname without `https://` or a trailing slash. No need to set PORT, DEBUG or database URLs. Apply staged changes and deploy. Railway reads `railway.toml`: build collects static files; the start command runs migrations against the mounted volume, creates the operator if missing, and runs one Gunicorn worker with two threads. No pre-deploy migration command (volume is unavailable then). Do not configure a continuous uptime monitor.

After login works, you may remove `POKER_PASSWORD` from Railway Variables and redeploy. Keep `POKER_USERNAME` and `DJANGO_SECRET_KEY`. The command will not overwrite an existing password; rotate via `python manage.py changepassword <username>` in the Railway service shell. If starting with a new empty volume, the initial password is required again. A newly deployed volume starts empty; your local data is not uploaded automatically. Do not delete the volume when redeploying.

## 4. Verify

- In a private browser window the public domain must redirect to `/login/`. Direct game pages and CSV downloads must also redirect. HTMX requests with a valid CSRF token after auth expires redirect to login, not a fragment; invalid CSRF submissions are rejected.
- Sign in and add two test players. Start game, inspect the Network tab for a `heartbeat/` request about every 2 minutes (204). No request before initiation or after final results. The persisted eight-hour deadline starts when the game is initiated, not when the browser opens. It does not reset on refresh. Older games without an initiation timestamp never start a heartbeat.
- Finish a test hand. Open the History CSV; it should be downloadable only while signed in. On Railway the database is `/data/db.sqlite3`; CSV files are `/data/game_history/`.
- Redeploy and verify the account, game and history survive. Sign out via Settings. Keep browser open during play; timers can be throttled by browsers or sleep, so the heartbeat is best-effort, not a guarantee. After closing the browser or finishing, Railway is free to sleep. If eight hours elapse, only keep-alive stops; the game itself remains usable.
- Check Usage and stay on Free, with no payment method. Keep an independent SQLite backup. Exporting CSV is not a full database backup. Download a consistent SQLite backup (use SQLite's backup API when live, not a raw copy during writes).

## Notes

This is a single trusted operator app, not a multi-user system. No signup, email or external authentication. Login attempts have a per-IP in-memory throttle that resets on container restart. Auth protects dynamic routes, while public JS assets contain no game data. Railway-provided HTTPS proxy headers are trusted only for this HTTP service; do not expose a TCP port. The existing browser Tailwind script is retained to minimize change; it is not a compiled production CSS pipeline. Test real Railway proxy headers, persistence and actual sleep behaviour after deploying. Do not expose a dev server publicly.

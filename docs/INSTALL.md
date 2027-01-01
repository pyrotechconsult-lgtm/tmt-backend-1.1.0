# TMT bar mill digital twin: install and deploy guide

Issue 1.1, 1 January 2027. For software version 1.1.0.

You will put two folders on GitHub as two repositories, then connect each to Render. The backend goes first because the frontend needs its address.

## 1. What you have

| File | Use |
|---|---|
| tmt-backend-1.1.0.zip | Python calculation service. Goes to GitHub repository `tmt-backend` |
| tmt-frontend-1.1.0.zip | Operator desk. Goes to GitHub repository `tmt-frontend` |

If version 1.0.0 is already on GitHub, read section 10 first. Accounts needed: GitHub and Render. For a local trial you also need Python 3.12 and Node.js 22.

## 2. Try it on your own computer (optional)

Extract the first ZIP into a folder named `tmt-backend` and the second into a folder named `tmt-frontend`. Open two terminal windows.

### Windows PowerShell, window 1: backend

```
cd tmt-backend
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-dev.txt
python -m pytest -q
python -m uvicorn app.main:app --port 8000
```

### Windows PowerShell, window 2: frontend

```
cd tmt-frontend
npm ci
npm run check
npm run build
node check.mjs
npm run serve
```

### Linux or macOS

Use the same commands with these two changes:

```
python3.12 -m venv .venv
source .venv/bin/activate
```

Open http://localhost:5173. The desk should show the plant overview within a few seconds. The test run should end with `207 passed`. API pages are at http://localhost:8000/docs.

## 3. Put the two folders on GitHub

### With the website, no command line

1. Sign in to GitHub. Select **New repository**. Name it `tmt-backend`. Choose **Private**. Do not add a README. Select **Create repository**.
2. Select **uploading an existing file**. Drag in everything from inside the extracted `tmt-backend` folder, not the folder itself.
3. Select **Commit changes**.
4. Repeat for `tmt-frontend`. Do not upload `node_modules` or `dist`.

The website upload can miss files whose names begin with a dot, such as `.python-version`, because some file managers hide them. Show hidden files first, or set the version in step 4.

### With Git

```
cd tmt-backend
git init -b main
git add .
git commit -m "TMT twin backend 1.1.0"
git remote add origin https://github.com/YOUR-NAME/tmt-backend.git
git push -u origin main
```

Repeat in `tmt-frontend` with its own repository address.

Check: `requirements.txt` must be visible on the first page of the backend repository, and `package.json` on the first page of the frontend repository. If you see a single folder instead, the files are one level too deep.

## 4. Deploy the backend on Render

1. In the Render dashboard select **New**, then **Web Service**.
2. Connect GitHub and choose `tmt-backend`.
3. Enter these settings.

| Setting | Value |
|---|---|
| Language | Python 3 |
| Branch | main |
| Root directory | leave empty |
| Build command | `python -m pip install -r requirements.txt` |
| Start command | `python -m uvicorn app.main:app --host 0.0.0.0 --port $PORT` |
| Health check path | `/healthz` |
| Environment variable ALLOWED_ORIGINS | `https://placeholder.invalid` for now |

4. If `.python-version` did not reach GitHub, add the environment variable PYTHON_VERSION with a full version such as `3.12.3`. Render's own default is a newer Python than this package was tested on.
5. Create the service and wait for the build to finish.
6. Open `https://YOUR-BACKEND.onrender.com/healthz`. It should answer `"status":"ready"`, `"version":"1.1.0"` and `"plant_write":false`.

Copy the backend address without any path after it.

## 5. Deploy the frontend on Render

1. Select **New**, then **Static Site**, and choose `tmt-frontend`.
2. Enter these settings.

| Setting | Value |
|---|---|
| Branch | main |
| Root directory | leave empty |
| Build command | `npm ci && npm run build` |
| Publish directory | `dist` |
| Environment variable API_BASE_URL | `https://YOUR-BACKEND.onrender.com` |

3. Create the site, wait for the build, and copy its address.

## 6. Allow the desk to call the backend

1. Open the backend service on Render, then **Environment**.
2. Set ALLOWED_ORIGINS to the frontend address, for example `https://tmt-frontend.onrender.com`. No slash at the end. Separate several addresses with commas. `*` is ignored on purpose.
3. Save. The service restarts.
4. Open the frontend address. The overview should load.

If you later change the backend address, update API_BASE_URL and redeploy the frontend, because the address is written into the site when it is built.

## 7. Choosing an instance

A free Render web service sleeps after 15 minutes without traffic and takes about a minute to wake. The desk tells you when it cannot reach the service; wait and select **Try again**.

One full plant calculation took 0.9 seconds and a 24-billet supervisory comparison 4.3 seconds on a 2-core test machine. Small instances have much less processor and will be several times slower. For demonstrations to clients use a paid instance that stays awake.

## 8. Check after deployment

1. Overview loads with a schematic and no red message.
2. Change **Speed** in the top bar. Values dim, then refresh.
3. Open **3D line**. Rolls turn and the bar glows.
4. Open **Supervisory control**. Three curves appear.
5. Open **Reference check**. Box inlet must read 1,005.92 °C and rebound 604.96 °C. These two numbers are the same in every version; they prove the reference model is intact.
6. Open **Literature check** with the integrated plant loaded. It should show 10 values inside and 4 outside. This view exists only from version 1.1.0.
7. Write down the two Git commit numbers and the date.

## 9. When something goes wrong

| What you see | Cause | Fix |
|---|---|---|
| Cannot reach the calculation service | Backend asleep, wrong API_BASE_URL, or ALLOWED_ORIGINS does not match | Open /healthz in the browser. If it answers, compare ALLOWED_ORIGINS with the desk address letter by letter |
| Build fails: requirements.txt not found | Files one folder too deep | Set Root directory to that folder, or upload again |
| Build fails while installing numpy or scipy | Wrong Python version | Set PYTHON_VERSION to 3.12.3 |
| Frontend build stops: API_BASE_URL must be an origin only | Address has a path or is not https | Use only `https://name.onrender.com` |
| Blank page after an update | Old files in the browser | Reload with Ctrl+F5 |
| 3D view replaced by a schematic | Browser has no WebGL | Use current Chrome or Edge with graphics acceleration on |
| "Blocked" in the alarm strip | The study is valid but infeasible | Read the named unit and reason, then change that setting |
| PowerShell refuses Activate.ps1 | Script policy | Run `Set-ExecutionPolicy -Scope Process RemoteSigned`, then activate again |
| ModuleNotFoundError: app | Command run from the wrong folder | Run it from the folder that contains `app` |

## 10. Updating and going back

### From version 1.0.0 to 1.1.0

1. In each repository mark the running version first, so you can return to it: `git tag v1.0.0`, then `git push origin v1.0.0`.
2. Replace the files in your repository folder with the files from the 1.1.0 ZIP. Keep the hidden `.git` folder.
3. Commit and push the backend first, then the frontend: `git add -A`, `git commit -m "TMT twin 1.1.0"`, `git push`.
4. No setting on Render changes.

Flowsheet files saved from 1.0.0 open in 1.1.0. Results move slightly because the spread coefficients were corrected. To repeat an old result, open **Steel and product** and set **Spread coefficients** to "As in version 1.0.0". A flowsheet saved from 1.1.0 contains model options that a 1.0.0 backend will refuse.

### Later changes

Push changes to `main`; Render rebuilds by itself. To go back, open the service on Render, find the earlier deploy and roll back to it. Roll back both services if the change touched both repositories.

## 11. Before using real plant data

- The package has no user accounts. Anyone with the address can use it. Put it behind your company's sign-in before entering confidential data.
- It has a 1 MB request limit but no rate limit. Ask your IT team to add one at the gateway.
- No data is stored on the server. Flowsheets are kept in the user's browser and in the files they save.
- Keep any plant connection read-only and inside the plant's approved data path. This service must never be a route to an actuator.

Render settings in this guide were checked against Render's documentation on 1 January 2027. The package itself has not been deployed to GitHub or Render by the developer; it was built, tested and run locally from the ZIP files.

# Publishing to GitHub

Target repository: **https://github.com/jiu-foreign/Unit-cell-doping-calculation-software**

The repository already exists (currently with only an initial `README.md`). The prepared repository
on the Desktop is source-only and GitHub-ready; this guide copies it into the existing repository
without losing the `.git` history.

Git is required for the command-line route. GitHub Desktop can be used instead if you prefer a GUI.

## Option A — command line (recommended)

### 1. Install Git (once)

```powershell
winget install --id Git.Git -e --source winget
```

Close and reopen the terminal so `git` is on `PATH`, then check:

```powershell
git --version
```

### 2. Clone the existing GitHub repository

```powershell
cd D:\桌面
git clone https://github.com/jiu-foreign/Unit-cell-doping-calculation-software.git
cd Unit-cell-doping-calculation-software
```

### 3. Copy the prepared repository over it

`/E` copies all subdirectories; `.git` is excluded so the clone's history is preserved.

```powershell
robocopy "D:\桌面\CellDopeEnum" "D:\桌面\Unit-cell-doping-calculation-software" /E /XD .git
```

This overwrites the minimal GitHub `README.md` with the full project README.

### 4. Commit and push

```powershell
git add -A
git status                 # review what will be committed
git commit -m "Add CellDopeEnum v1.3.0: source, plugins, tests, docs, CI"
git push origin main
```

If Git asks for an identity:

```powershell
git config user.name "Your Name"
git config user.email "you@example.com"
```

When prompted to sign in, choose **Sign in with your browser** (Git Credential Manager), or use a
personal access token as the password.

### 5. Confirm

Open https://github.com/jiu-foreign/Unit-cell-doping-calculation-software — the README, `dopenum/`,
`plugins/`, `docs/`, `.github/` and tests should be visible.

## Option B — GitHub Desktop (GUI)

1. Install GitHub Desktop and sign in to the `jiu-foreign` account.
2. **File → Clone repository → URL**, paste
   `https://github.com/jiu-foreign/Unit-cell-doping-calculation-software.git`, choose
   `D:\桌面\Unit-cell-doping-calculation-software`.
3. Open the cloned folder and copy **all contents** of `D:\桌面\CellDopeEnum` into it, replacing the
   existing `README.md`.
4. GitHub Desktop lists the changes. Summary:
   `Add CellDopeEnum v1.3.0: source, plugins, tests, docs, CI` → **Commit to main** → **Push origin**.

## Option C — web upload (small repos only)

GitHub's web uploader does not extract ZIP files and can mishandle hidden folders such as `.github`.
It is workable for a quick test but not recommended for this repository.

1. Unzip `CellDopeEnum_GitHub_v1.3.0.zip`.
2. On the repository page: **Add file → Upload files**.
3. Drag the **contents** of the `CellDopeEnum` folder (not the folder itself) into the page.
4. Commit with a message, then verify `.github/workflows/ci.yml` was uploaded.

## Do not upload binaries to the repository

The Windows portable build is ~144 MB. Keep it out of Git; attach it to a GitHub Release:

1. Build on Windows from a clean checkout:
   ```powershell
   pip install -r requirements-dev.txt pyinstaller
   python packaging/build_portable.py
   ```
2. Repository → **Releases → Create a new release**, tag `v1.3.0`.
3. Upload `dist/CellDopeEnum_Portable_v1.3.0.zip` as a release asset.
4. Mention in the release notes that the portable build is self-contained and offline.

## After publishing

- Update the repository **About** description and topics:
  `materials-science`, `doping`, `symmetry`, `crystallography`, `pymatgen`, `spglib`, `python`,
  `tkinter`.
- Enable **Actions** so the included CI workflow runs.
- Enable private vulnerability reporting under **Security**.
- If you change the maintainer/copyright, update `LICENSE`, `CITATION.cff`, `README.md` and
  `pyproject.toml`.

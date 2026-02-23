# CoCoT Viewer (GitHub Pages Demo)

Lightweight subset of the CoCoT Trace Viewer for deployment on GitHub Pages. Uses a smaller number of datapoints to keep the site fast and within size limits.

## Generate

From the project root:

```bash
# Default: 30 samples per model/condition
python cocot-viewer/generate_viewer.py

# Custom sample count (e.g., 50)
python cocot-viewer/generate_viewer.py --max-samples 50
```

This produces:
- `cocot-viewer/index.html` – self-contained viewer with embedded data
- `cocot-viewer/data/vague/images/` – copied images for the subset
- `cocot-viewer/data/moments/frames/` – copied video frames (if MoMentS data exists)

## Deploy to GitHub Pages

### Option 1: `docs/` folder (recommended)

1. Generate the viewer: `python cocot-viewer/generate_viewer.py`
2. Copy contents to `docs/`:
   ```bash
   cp -r cocot-viewer/* docs/
   ```
3. In repo **Settings → Pages**, set source to "Deploy from a branch" and choose the branch + `/docs` folder.
4. Push. The site will be at `https://<username>.github.io/<repo>/`

### Option 2: `gh-pages` branch

1. Generate the viewer
2. Create and push a `gh-pages` branch with the contents of `cocot-viewer/`:
   ```bash
   git checkout --orphan gh-pages
   git rm -rf .
   cp -r cocot-viewer/* .
   git add .
   git commit -m "Deploy CoCoT viewer"
   git push origin gh-pages
   ```
3. In **Settings → Pages**, set source to the `gh-pages` branch.

### Option 3: GitHub Actions

Add a workflow that runs `generate_viewer.py` and deploys the `cocot-viewer/` output.

## Local preview

```bash
cd cocot-viewer
python -m http.server 8080
# Open http://localhost:8080
```

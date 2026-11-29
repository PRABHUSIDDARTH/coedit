# Product page

This folder is the **built output** of [`../launch-site/`](../launch-site/). Do not edit the files by hand. Vercel serves this folder with **no build step**.

## Update the page

```
cd launch-site
pnpm install --frozen-lockfile
pnpm build
```

Then replace everything in `website/` except this file and `vercel.json` with the contents of `launch-site/dist/`, and merge to `main`.

## Preview this folder

```
python3 -m http.server 4173 --bind 127.0.0.1 -d website
```

## Deploy on Vercel

Import this repository, set **Root Directory** to `website`, set the framework preset to **Other** and leave the build command empty.

Font and three.js licences are in `licenses/`.

## Restore the previous page

The earlier hand-written page is in Git history, at commit `bcfa8ac`.

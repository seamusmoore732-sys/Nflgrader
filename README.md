# NFL Game Grader (self-updating)
1. Create a GitHub repo and upload everything in this folder (keep the `.github` folder).
2. Repo Settings > Pages > Deploy from branch `main`, folder `/docs`.
3. Actions tab > "Update NFL Game Grader" > Run workflow (first run pulls ~4,500 games; later runs only fetch new ones).
4. It then refreshes every Tuesday. Your site: https://YOUR-USERNAME.github.io/YOUR-REPO/

Test locally first: `pip install requests && python build.py --start 2022 --end 2022`, then open docs/index.html.
Hand-picked legacy scores and notes live in overrides.json; everything else is computed from ESPN scoring and win-probability data.

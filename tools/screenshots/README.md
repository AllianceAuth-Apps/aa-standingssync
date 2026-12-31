# Screenshots for the README

These scripts take all screenshots in `assets/` from a temporary site with fake data, so they can be refreshed after UI changes and always look the same. Your dev site, its database and its Redis are not touched.

## Prerequisites

- An active virtual environment with this app installed in editable mode, including its test dependencies: `pip install -e ".[test]"`
- Playwright with Chromium, and a Markdown library for the preview:

  ```sh
  pip install playwright markdown-it-py
  playwright install chromium
  ```

- Internet access, because the pages load portraits and libraries

## Procedure

Run all commands in the repo root.

1. Take the screenshots:

   ```sh
   bash tools/screenshots/run.sh
   ```

   They are saved in `.temp/screenshots/`, which is gitignored.

2. Look at every image, and copy the ones you want to `assets/`

3. Check how the README looks with them:

   ```sh
   python tools/screenshots/preview_readme.py
   ```

   This creates `.temp/screenshots/readme_preview.png`.

## Conventions

- **Look**: dark theme, sidebar collapsed, window 1536 pixels wide at 1.25 scale, which gives images 1920 pixels wide
- **Cropping**: whole pages with the menu bar, cut off just below the content
- **Names**: invented names for characters and corporations. Real players must not appear.
- **Portraits and logos**: IDs of NPC agents and NPC corporations, because the ID decides which image is shown. A random ID can show a real player. Alliances have IDs that do not exist in the game, so they get a neutral logo.
- **Dates**: relative to today, and consistent with each other
- **Rows**: enough to look realistic, but not more than 10, so that a table has only one page

## Files

File | Purpose
-- | --
`pages.py` | Defines the screenshots: name, path and an optional function that prepares the page, e.g. fills a form
`preview_readme.py` | Renders the README with the local images
`run.sh` | Sets up the temporary site, takes the screenshots and removes the site again
`seed.py` | Creates the fake data
`shoot.py` | Takes the screenshots
`shot_session.py` | Creates the login session
`shot_settings.py` | Settings of the temporary site

To add a screenshot, add it to `pages.py`, and the data it needs to `seed.py`. To use the scripts for another app, copy the folder, replace `pages.py` and `seed.py`, and change the image URL in `preview_readme.py`.

## Known problems

- **"Executable doesn't exist"**: Playwright was updated. Run `playwright install chromium` again.
- **Redis connection errors** in the terminal or in `server.log`: These are expected, as the temporary site has no Redis. The run was successful if every page is listed with status 200.
- **`[!NOTE]` and `[!TIP]` in the preview**: They are shown as plain text. GitHub renders them as boxes.

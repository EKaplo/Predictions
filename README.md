# MatchSight AI

A small local soccer analysis site. It uses API Ninjas for fixtures, squads, and standings, and PitchAPI for match and player statistics.

Player search suggestions are filtered to the active squads in the displayed next fixture. Selecting a player refreshes that fixture's estimates without requiring a separate search button.

## Requirements

- Python 3.10 or later
- API Ninjas soccer API key
- PitchAPI key

The server uses Python's standard library; no package installation is required.

## Run on macOS

1. Create a **private** GitHub repository and push this project to it (commands below).
2. On your Mac, open Terminal and clone your repository:

   ```sh
   git clone https://github.com/YOUR_GITHUB_NAME/YOUR_REPOSITORY.git
   cd YOUR_REPOSITORY
   ```

3. Set your API keys in the Terminal session. Replace the placeholders with your own keys:

   ```sh
   export API_NINJA_KEY='YOUR_API_NINJAS_KEY'
   export PITCHAPI_API_KEY='YOUR_PITCHAPI_KEY'
   ```

4. Start the website:

   ```sh
   python3 server.py
   ```

5. Open [http://127.0.0.1:4173](http://127.0.0.1:4173).

Keep the Terminal window running while using the site. Press `Control+C` there to stop the server. Your prediction history is stored locally in `predictions.db` and is intentionally not included in Git.

## Push this folder to GitHub

Create an empty repository on GitHub first. In Terminal or PowerShell, from this project folder, run:

```sh
git init -b main
git add .gitignore README.md index.html app.js styles.css server.py test_player_availability.py
git status
git commit -m "Initial MatchSight AI project"
git remote add origin https://github.com/YOUR_GITHUB_NAME/YOUR_REPOSITORY.git
git push -u origin main
```

Check `git status` before committing. API keys, the local prediction database, and Python cache files are excluded by `.gitignore`; never paste API keys into source files or commit them.

## Run the tests

```sh
python3 -m unittest -v test_player_availability
```

## Configuration

- `API_NINJA_KEY`: required for API Ninjas data.
- `PITCHAPI_API_KEY`: optional, enables PitchAPI match, player, and team-logo data.
- `PORT`: optional; defaults to `4173`.
- `MATCHSIGHT_DB`: optional path for the local SQLite prediction history.

The connected APIs do not currently provide medical injury reports, so injury status is reported as unknown.

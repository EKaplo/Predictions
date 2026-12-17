const teams = {
  arsenal: {
    name: "Arsenal", short: "ARS", color: "#d82945", opponent: "Manchester City",
    opponentShort: "MCI", opponentColor: "#58b3d9", date: "Sat 21 Dec · 17:30",
    venue: "Emirates Stadium", probabilities: [58, 24, 18], confidence: 82,
    form: "WWWWD", formMeta: "12 goals · 3 conceded", h2h: "Arsenal 2–1 Man City",
    players: [
      ["Bukayo Saka", "RW", 4.1, "7.8"],
      ["Martin Ødegaard", "AM", 3.6, "7.6"],
      ["Declan Rice", "CM", 3.2, "7.5"]
    ]
  },
  liverpool: {
    name: "Liverpool", short: "LIV", color: "#b91f36", opponent: "Chelsea",
    opponentShort: "CHE", opponentColor: "#3155a6", date: "Sun 22 Dec · 16:30",
    venue: "Anfield", probabilities: [54, 27, 19], confidence: 79,
    form: "WDWWL", formMeta: "10 goals · 4 conceded", h2h: "Liverpool 2–2 Chelsea",
    players: [["Mohamed Salah", "RW", 5.2, "8.1"], ["Luis Díaz", "LW", 3.8, "7.7"], ["Ryan Gravenberch", "CM", 3.1, "7.4"]]
  },
  "manchester city": {
    name: "Manchester City", short: "MCI", color: "#58b3d9", opponent: "Arsenal",
    opponentShort: "ARS", opponentColor: "#d82945", date: "Sat 21 Dec · 17:30",
    venue: "Emirates Stadium", probabilities: [18, 24, 58], confidence: 82,
    form: "WDLWW", formMeta: "11 goals · 5 conceded", h2h: "Arsenal 2–1 Man City",
    players: [["Erling Haaland", "ST", 5.4, "8.0"], ["Kevin De Bruyne", "AM", 4.2, "7.8"], ["Phil Foden", "RW", 3.7, "7.5"]]
  },
  chelsea: {
    name: "Chelsea", short: "CHE", color: "#3155a6", opponent: "Liverpool",
    opponentShort: "LIV", opponentColor: "#b91f36", date: "Sun 22 Dec · 16:30",
    venue: "Anfield", probabilities: [19, 27, 54], confidence: 79,
    form: "DLWDL", formMeta: "8 goals · 7 conceded", h2h: "Liverpool 2–2 Chelsea",
    players: [["Cole Palmer", "AM", 4.5, "7.9"], ["Nicolas Jackson", "ST", 3.4, "7.3"], ["Enzo Fernández", "CM", 2.9, "7.2"]]
  }
};

const input = document.getElementById("teamInput");
const sendButton = document.getElementById("sendButton");
const results = document.getElementById("results");
const welcome = document.getElementById("welcome");
const suggestions = document.getElementById("suggestions");
let currentAnalysisTeam = "";

function formDots(form) {
  return [...form].map(result => `<i class="${result.toLowerCase()}">${result}</i>`).join("");
}

function render(team) {
  currentAnalysisTeam = team.team;
  const [win, draw, loss] = team.probabilities;
  const predicted = win >= loss ? team.team : team.opponent;
  const tooltipText = value => String(value || "")
    .replaceAll("&", "&amp;")
    .replaceAll('"', "&quot;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;");
  const safeImageUrl = value => {
    try {
      const url = new URL(value);
      return url.protocol === "https:" ? url.href : "";
    } catch {
      return "";
    }
  };
  const crestMarkup = (logo, name, abbreviation, color, className) => {
    const imageUrl = safeImageUrl(logo);
    if (!imageUrl) {
      return `<div class="${className}" style="background:${color}" role="img" aria-label="${tooltipText(name)}">${tooltipText(abbreviation)}</div>`;
    }
    return `<div class="${className} has-logo" data-fallback-color="${color}" role="img" aria-label="${tooltipText(name)}">
      <img class="team-logo" src="${tooltipText(imageUrl)}" alt="" data-fallback="${tooltipText(abbreviation)}" loading="lazy">
    </div>`;
  };
  const rawPlayers = Array.isArray(team.players) ? team.players : [];
  const hasRecentAppearanceData = player =>
    Number.isInteger(player.appearances) &&
    Number.isInteger(player.recentMatches) &&
    player.lastAppearanceDate;
  const displayStat = value => value === null || value === undefined ? "—" : value;
  const playerGameDetails = player => {
    const games = Array.isArray(player.recentGameStats) ? player.recentGameStats : [];
    if (!games.length) {
      return `<div class="player-game-empty">Per-match stats are unavailable from the match feed.</div>`;
    }
    return `<div class="player-game-details">
      <strong>Last ${games.length} team matches</strong>
      <table><thead><tr><th>Date</th><th>Opponent</th><th>Goals</th><th>Assists</th><th>Shots</th><th>Shots on target</th></tr></thead>
      <tbody>${games.map(game => `<tr>
        <td>${tooltipText(game.date || "Date unavailable")}</td>
        <td>${tooltipText(game.opponent || "Opponent unavailable")}</td>
        ${game.appeared
          ? `<td>${displayStat(game.goals)}</td><td>${displayStat(game.assists)}</td><td>${displayStat(game.shots)}</td><td>${displayStat(game.shotsOnTarget)}</td>`
          : `<td colspan="4" class="player-no-appearance">No appearance record in the player-stats feed</td>`}
      </tr>`).join("")}</tbody></table>
    </div>`;
  };
  const playerRows = rawPlayers
    .filter(player => player.scoreProbability !== undefined && hasRecentAppearanceData(player))
    .map((player, index) => `<tr><td><button class="player-detail-toggle" type="button" aria-expanded="false" aria-controls="player-detail-${index}" data-player-detail="${index}">${tooltipText(player.name)}</button>${player.isSearchedPlayer ? `<span class="searched-player-badge">Search result</span>` : ""}<small>${tooltipText(player.team)} · ${player.appearances}/${player.recentMatches} recent matches · last played ${tooltipText(player.lastAppearanceDate)}</small></td>
      <td><span class="probability-badge has-tooltip" tabindex="0" data-tooltip="${tooltipText(player.scoreExplanation)}">${player.scoreProbability}%</span></td>
      <td><span class="probability-badge has-tooltip" tabindex="0" data-tooltip="${tooltipText(player.assistExplanation)}">${player.assistProbability}%</span></td>
      <td><span class="probability-badge has-tooltip" tabindex="0" data-tooltip="${tooltipText(player.sotExplanation)}">${player.sotProbability}%</span></td>
      <td><span class="probability-badge has-tooltip" tabindex="0" data-tooltip="${tooltipText(player.shotExplanation)}">${player.shotProbability}%</span></td></tr>
      <tr class="player-detail-row" id="player-detail-${index}" hidden><td colspan="5">${playerGameDetails(player)}</td></tr>`)
    .join("");
  const searchedPlayer = team.searchedPlayer;
  const searchedPlayerMessage = searchedPlayer
    ? searchedPlayer.included
      ? `${searchedPlayer.name} is included in the event likelihoods using recent match data.`
      : `No verifiable recent-match data was found for ${searchedPlayer.name}; event likelihoods are withheld.`
    : "";
  const availabilityRows = (team.availability || []).slice(0, 8).map(player => `
    <div class="availability-row"><div><strong>${player.name}</strong><span>${player.team} · ${player.position || "Position unavailable"}</span></div><b>${player.status}</b></div>
  `).join("") || `<div class="availability-empty">No suspension or roster-status flags were returned. This does not confirm that players are medically fit.</div>`;
  const hasUnverifiedPlayerProbabilities = rawPlayers.some(player =>
    player.scoreProbability !== undefined && !hasRecentAppearanceData(player));
  const playerPredictionsNote = team.playerPredictionsNote || (
    hasUnverifiedPlayerProbabilities
      ? "Player probabilities were withheld because this server response has no verified recent-appearance dates. Injury status is also unavailable from the connected APIs."
      : "Player estimates use recent match participation only; injury status is not available from the connected APIs."
  );
  const calibration = team.calibration || {};
  const score = team.predictedScore || { team: 1, opponent: 1 };
  const teamStats = team.predictedTeamStats || {};
  const h2hDate = team.h2hDate ? new Date(`${team.h2hDate}T12:00:00Z`).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" }) : "Date unavailable";
  const refreshedAt = team.dataRefreshedAt
    ? new Date(team.dataRefreshedAt).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit", timeZone: "UTC" })
    : "Now";
  const formatRecentMatches = matches => (matches || []).map(match => {
    const date = match.date ? new Date(`${match.date}T12:00:00Z`).toLocaleDateString("en-GB", { day: "numeric", month: "short", timeZone: "UTC" }) : "Date";
    return `<span class="recent-match" title="${match.opponent} ${match.score} · ${date}">${match.result}<small>${date}</small></span>`;
  }).join("");

  results.innerHTML = `
    <div class="result-header">
      <h3>Next match prediction</h3>
      <div class="confidence">AI confidence <strong>${team.confidence}%</strong><small>Data refreshed ${refreshedAt} UTC · every ${team.autoRefreshMinutes || 15} min</small></div>
    </div>
    <div class="match-grid">
      <section class="card match-card">
        <div class="fixture-label"><span>${team.competition}</span><span>${team.date}</span></div>
        <div class="teams-row">
          <div class="club">${crestMarkup(team.teamLogo, team.team, team.teamShort, "#d82945", "crest")}<span class="club-name">${team.team}</span></div>
          <span class="versus">VS</span>
          <div class="club">${crestMarkup(team.opponentLogo, team.opponent, team.opponentShort, "#3155a6", "crest")}<span class="club-name">${team.opponent}</span></div>
        </div>
        <div class="probabilities">
          <div class="prob win has-tooltip" tabindex="0" data-tooltip="${tooltipText(team.probabilityExplanations?.win)}"><strong>${win}%</strong><span>${team.team} win</span></div>
          <div class="prob draw has-tooltip" tabindex="0" data-tooltip="${tooltipText(team.probabilityExplanations?.draw)}"><strong>${draw}%</strong><span>Draw</span></div>
          <div class="prob loss has-tooltip" tabindex="0" data-tooltip="${tooltipText(team.probabilityExplanations?.loss)}"><strong>${loss}%</strong><span>${team.opponent} win</span></div>
        </div>
        <div class="score-prediction"><span>Predicted score</span><strong>${team.teamShort} ${score.team} – ${score.opponent} ${team.opponentShort}</strong></div>
      </section>

      <aside class="card insight-card">
        <h4>AI insight</h4>
        <div class="prediction-call"><span>↗</span>${predicted} most likely to win</div>
        <div class="insight-row" style="margin-top:8px"><span>Venue</span><strong>${team.venue}</strong></div>
        <div class="insight-row"><span>Last H2H</span><strong>${team.h2h}<small>${h2hDate}</small></strong></div>
        <div class="insight-row"><span>Recent form</span><strong>${team.form}</strong></div>
      </aside>

      <section class="card team-prediction-card">
        <h4>Team totals · ${team.predictedTeamStatsSource || "PitchAPI match data"}</h4>
        <div class="team-prediction-grid">
          <div><strong>${team.team}</strong><span>${teamStats.team?.shots?.toFixed(1) || "—"} shots</span><span>${teamStats.team?.shotsOnTarget?.toFixed(1) || "—"} on target</span><span>${teamStats.team?.xg?.toFixed(2) || "—"} xG</span></div>
          <div><strong>${team.opponent}</strong><span>${teamStats.opponent?.shots?.toFixed(1) || "—"} shots</span><span>${teamStats.opponent?.shotsOnTarget?.toFixed(1) || "—"} on target</span><span>${teamStats.opponent?.xg?.toFixed(2) || "—"} xG</span></div>
        </div>
      </section>

      <section class="card learning-card">
        <h4>Learning performance</h4>
        <div class="learning-grid">
          <div><strong>${calibration.sampleSize || 0}</strong><span>completed matches</span></div>
          <div><strong>${calibration.scoreError || 0}</strong><span>average score goal error</span></div>
          <div><strong>${calibration.winBrier || 0}</strong><span>outcome error score</span></div>
          <div><strong>${calibration.playerGoalBias || 0}</strong><span>player goal bias</span></div>
        </div>
        <button class="reconcile-button" id="reconcileButton" type="button">Check for completed matches</button>
      </section>

      <section class="card availability-card">
        <h4>Injury status · unknown</h4>
        ${availabilityRows}
        <p>${team.availabilitySource || "Medical injury status requires a dedicated injury feed."}</p>
      </section>

      <section class="card form-card">
        <h4>Team form · ${team.formSource || "PitchAPI match history"}</h4>
        <div class="form-grid">
          <div class="form-team">
            ${crestMarkup(team.teamLogo, team.team, team.teamShort, "#d82945", "mini-crest")}
            <div><strong>${team.team}</strong><div class="form-meta"><div class="form-dots">${formDots(team.form)}</div><span>${team.formMeta}</span></div><div class="recent-match-list">${formatRecentMatches(team.teamRecentMatches)}</div></div>
          </div>
          <div class="form-team">
            ${crestMarkup(team.opponentLogo, team.opponent, team.opponentShort, "#3155a6", "mini-crest")}
            <div><strong>${team.opponent}</strong><div class="form-meta"><div class="form-dots">${formDots(team.opponentForm)}</div><span>${team.opponentFormMeta}</span></div><div class="recent-match-list">${formatRecentMatches(team.opponentRecentMatches)}</div></div>
          </div>
        </div>
      </section>

      <section class="card players-card">
        <h4>Player event likelihood · next match</h4>
        <div class="player-search-form">
          <label for="playerSearchInput">Looking for a player not listed?</label>
          <div class="player-search-control"><input id="playerSearchInput" type="search" value="${tooltipText(searchedPlayer?.name || "")}" placeholder="Search players in this fixture" autocomplete="off" role="combobox" aria-autocomplete="list" aria-controls="playerSearchOptions" aria-expanded="false"></div>
          <div class="player-search-options" id="playerSearchOptions" role="listbox" hidden></div>
          <small>Suggestions are limited to active squads in this fixture. Recent match data is required for an estimate.</small>
        </div>
        ${searchedPlayerMessage ? `<p class="searched-player-message">${tooltipText(searchedPlayerMessage)}</p>` : ""}
        <table class="player-table">
          <thead><tr><th>Player</th><th>Score</th><th>Assist</th><th>Shot on target</th><th>Any shot</th></tr></thead>
          <tbody>${playerRows || `<tr><td colspan="5">No verifiable recent appearances are available, so player event probabilities are being withheld.</td></tr>`}</tbody>
        </table>
        <p class="player-data-note">${playerPredictionsNote}</p>
      </section>
    </div>
  `;
  results.querySelectorAll(".team-logo").forEach(image => {
    image.addEventListener("error", () => {
      const crest = image.parentElement;
      crest.classList.remove("has-logo");
      crest.style.background = crest.dataset.fallbackColor;
      crest.textContent = image.dataset.fallback;
    }, { once: true });
  });
  results.querySelectorAll(".player-detail-toggle").forEach(button => {
    button.addEventListener("click", () => {
      const details = document.getElementById(button.getAttribute("aria-controls"));
      if (!details) return;
      const isExpanded = button.getAttribute("aria-expanded") === "true";
      button.setAttribute("aria-expanded", String(!isExpanded));
      details.hidden = isExpanded;
    });
  });
  const playerSearchInput = document.getElementById("playerSearchInput");
  const playerSearchOptions = document.getElementById("playerSearchOptions");
  const fixturePlayers = [...new Map(
    (team.playerSearchOptions || [])
      .filter(option => option.name && option.team)
      .map(option => [`${option.name.toLowerCase()}|${option.team.toLowerCase()}`, option])
  ).values()];
  const closePlayerSuggestions = () => {
    playerSearchOptions.hidden = true;
    playerSearchInput.setAttribute("aria-expanded", "false");
  };
  playerSearchInput.addEventListener("input", () => {
    const query = playerSearchInput.value.trim().toLocaleLowerCase();
    const matches = query
      ? fixturePlayers.filter(option => option.name.toLocaleLowerCase().includes(query))
      : [];
    playerSearchOptions.innerHTML = matches.map((option, index) =>
      `<button type="button" class="player-search-option" role="option" aria-selected="false" data-player-index="${index}">${tooltipText(option.name)}<small>${tooltipText(option.team)}</small></button>`
    ).join("");
    playerSearchOptions.hidden = matches.length === 0;
    playerSearchInput.setAttribute("aria-expanded", String(matches.length > 0));
    playerSearchOptions.querySelectorAll(".player-search-option").forEach(button => {
      button.addEventListener("click", () => {
        const selected = matches[Number(button.dataset.playerIndex)];
        playerSearchInput.value = selected.name;
        closePlayerSuggestions();
        input.value = currentAnalysisTeam;
        analyze(currentAnalysisTeam, selected);
      });
    });
  });
  playerSearchInput.addEventListener("keydown", event => {
    if (event.key === "Escape") closePlayerSuggestions();
    if (event.key === "ArrowDown" && !playerSearchOptions.hidden) {
      event.preventDefault();
      playerSearchOptions.querySelector("button")?.focus();
    }
  });
  playerSearchOptions.addEventListener("focusout", event => {
    if (!playerSearchOptions.contains(event.relatedTarget) && event.relatedTarget !== playerSearchInput) {
      closePlayerSuggestions();
    }
  });
  const reconcileButton = document.getElementById("reconcileButton");
  if (reconcileButton) {
    reconcileButton.addEventListener("click", async () => {
      reconcileButton.disabled = true;
      reconcileButton.textContent = "Checking...";
      try {
        const response = await fetch("/api/reconcile");
        const data = await response.json();
        reconcileButton.textContent = data.reconciled
          ? `${data.reconciled} match${data.reconciled === 1 ? "" : "es"} reconciled`
          : "No finalized matches ready";
      } catch (error) {
        reconcileButton.textContent = "Check failed";
      }
    });
  }
  results.hidden = false;
  welcome.classList.add("compact");
  suggestions.style.display = "none";
}

async function analyze(query = input.value.trim(), playerOption = null) {
  query = query.trim();
  if (!query) {
    input.focus();
    return;
  }
  sendButton.disabled = true;
  input.disabled = true;
  try {
    const params = new URLSearchParams({ q: query });
    if (playerOption) {
      params.set("player", playerOption.name);
      params.set("player_team", playerOption.team);
    }
    const response = await fetch(`/api/analyze?${params}`);
    const team = await response.json();
    if (!response.ok) throw new Error(team.error || "Unable to analyze team");
    render(team);
  } catch (error) {
    results.innerHTML = `<div class="card" style="padding:20px;color:#eb6a6a">${error.message}</div>`;
    results.hidden = false;
  } finally {
    sendButton.disabled = false;
    input.disabled = false;
  }
}

document.getElementById("searchForm").addEventListener("submit", event => {
  event.preventDefault();
  analyze();
});
let suggestionTimer = null;
let suggestionRequest = 0;
input.addEventListener("input", () => {
  clearTimeout(suggestionTimer);
  const query = input.value.trim();
  const requestId = ++suggestionRequest;
  if (query.length < 3) {
    document.getElementById("searchSuggestions").innerHTML = "";
    return;
  }
  suggestionTimer = setTimeout(async () => {
    try {
      const response = await fetch(`/api/suggest?q=${encodeURIComponent(query)}`);
      const data = await response.json();
      if (requestId !== suggestionRequest) return;
      const datalist = document.getElementById("searchSuggestions");
      datalist.innerHTML = (data.suggestions || []).map(item =>
        `<option value="${item.label.replaceAll('"', "&quot;")}">${item.kind === "player" ? `Player · ${item.label}` : item.label}</option>`
      ).join("");
    } catch (_) {}
  }, 500);
});
suggestions.addEventListener("click", event => {
  if (!event.target.dataset.team) return;
  input.value = event.target.dataset.team;
  analyze();
});
document.getElementById("newAnalysis").addEventListener("click", () => {
  input.value = "";
  showPrediction();
});
document.getElementById("themeButton").addEventListener("click", () => document.body.classList.toggle("dark"));

const topTitle = document.querySelector(".topbar h1");

function setActiveView(view) {
  document.querySelectorAll(".nav-item").forEach(button => {
    button.classList.toggle("active", button.dataset.view === view);
  });
}

async function showTeams() {
  setActiveView("teams");
  topTitle.textContent = "Teams";
  welcome.hidden = true;
  document.getElementById("promptSection").hidden = true;
  results.hidden = false;
  results.innerHTML = `<div class="card tab-loading">Loading league table...</div>`;
  try {
    const leagueSelect = `<select id="leagueSelect" class="league-select" aria-label="League"><option value="epl">Premier League</option><option value="laliga">La Liga</option><option value="bundesliga">Bundesliga</option><option value="seriea">Serie A</option><option value="ligue1">Ligue 1</option><option value="eredivisie">Eredivisie</option><option value="primeiraliga">Primeira Liga</option><option value="mls">MLS</option></select>`;
    const response = await fetch("/api/teams?league=epl");
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || "Unable to load teams");
    results.innerHTML = `
      <div class="tab-header"><h3>League table</h3>${leagueSelect}</div>
      <section class="card table-card">
        <table class="standings-table">
          <thead><tr><th>Pos</th><th>Team</th><th>P</th><th>W</th><th>D</th><th>L</th><th>GD</th><th>Pts</th></tr></thead>
          <tbody>${data.teams.map(row => `
            <tr><td>${row.league_rank}</td><td><strong>${row.team.name}</strong></td><td>${row.games_played}</td><td>${row.wins}</td><td>${row.draws}</td><td>${row.losses}</td><td>${row.goal_difference}</td><td><strong>${row.points}</strong></td></tr>
          `).join("")}</tbody>
        </table>
      </section>
    `;
    document.getElementById("leagueSelect")?.addEventListener("change", async event => {
      const response = await fetch(`/api/teams?league=${encodeURIComponent(event.target.value)}`);
      const data = await response.json();
      if (!response.ok) return;
      const tbody = results.querySelector(".standings-table tbody");
      tbody.innerHTML = data.teams.map(row => `
        <tr><td>${row.league_rank}</td><td><strong>${row.team.name}</strong></td><td>${row.games_played}</td><td>${row.wins}</td><td>${row.draws}</td><td>${row.losses}</td><td>${row.goal_difference}</td><td><strong>${row.points}</strong></td></tr>
      `).join("");
    });
  } catch (error) {
    results.innerHTML = `<div class="card tab-error">${error.message}</div>`;
  }
}

async function showFixtures() {
  setActiveView("fixtures");
  topTitle.textContent = "Fixtures";
  welcome.hidden = true;
  document.getElementById("promptSection").hidden = true;
  results.hidden = false;
  results.innerHTML = `<div class="card tab-loading">Loading upcoming fixtures...</div>`;
  try {
    const response = await fetch("/api/fixtures");
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || "Unable to load fixtures");
    results.innerHTML = `
      <div class="tab-header"><h3>Upcoming fixtures</h3><span>Premier League</span></div>
      <section class="fixture-list card">${data.fixtures.map(match => `
        <button class="fixture-row" data-team="${match.home_team.name}">
          <div><small>${match.date}</small><strong>${match.home_team.name}</strong></div>
          <span>vs</span>
          <div><small>${match.venue?.name || "Venue TBD"}</small><strong>${match.away_team.name}</strong></div>
        </button>
      `).join("")}</section>
    `;
    results.querySelectorAll(".fixture-row").forEach(button => {
      button.addEventListener("click", () => {
        input.value = button.dataset.team;
        showPrediction();
      });
    });
  } catch (error) {
    results.innerHTML = `<div class="card tab-error">${error.message}</div>`;
  }
}

async function showHistory() {
  setActiveView("history");
  topTitle.textContent = "Prediction history";
  welcome.hidden = true;
  document.getElementById("promptSection").hidden = true;
  results.hidden = false;
  results.innerHTML = `<div class="card tab-loading">Loading prediction history...</div>`;
  try {
    const response = await fetch("/api/history");
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || "Unable to load history");
    const calibration = data.calibration;
    results.innerHTML = `
      <div class="tab-header"><h3>Prediction history</h3><span>${calibration.sampleSize} reconciled matches</span></div>
      <section class="learning-card card">
        <div class="learning-grid">
          <div><strong>${calibration.scoreError}</strong><span>average score goal error</span></div>
          <div><strong>${calibration.winBrier}</strong><span>outcome error score</span></div>
          <div><strong>${calibration.playerGoalBias}</strong><span>player goal bias</span></div>
        </div>
      </section>
      <section class="fixture-list card">${data.history.length ? data.history.map(match => {
        const predicted = `${match.predictedScore.team}-${match.predictedScore.opponent}`;
        const actual = `${match.actualScore.team}-${match.actualScore.opponent}`;
        return `<div class="history-row"><div><small>${match.date}</small><strong>${match.team} vs ${match.opponent}</strong></div><div><span>Predicted</span><b>${predicted}</b></div><div><span>Actual</span><b>${actual}</b></div></div>`;
      }).join("") : `<div class="availability-empty">No reconciled matches yet.</div>`}</section>
    `;
  } catch (error) {
    results.innerHTML = `<div class="card tab-error">${error.message}</div>`;
  }
}

function showPrediction() {
  setActiveView("prediction");
  topTitle.textContent = "Match Analysis";
  welcome.hidden = false;
  document.getElementById("promptSection").hidden = false;
  if (input.value.trim()) analyze();
  else {
    results.hidden = true;
    welcome.classList.remove("compact");
  }
}

document.querySelectorAll(".nav-item").forEach(button => {
  button.addEventListener("click", () => {
    if (button.dataset.view === "teams") showTeams();
    else if (button.dataset.view === "fixtures") showFixtures();
    else if (button.dataset.view === "history") showHistory();
    else showPrediction();
  });
});

setInterval(() => {
  if (input.value.trim() && !results.hidden) analyze();
}, 15 * 60 * 1000);

document.addEventListener("visibilitychange", () => {
  if (!document.hidden && input.value.trim() && !results.hidden) analyze();
});

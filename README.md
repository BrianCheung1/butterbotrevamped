# ButterBot Revamped

ButterBot Revamped is a newly updated version of the original ButterBot, designed for a smoother, faster, and more maintainable experience. This bot combines fun economy games, stats tracking, and server management tools, all backed by a modular codebase and a revamped SQLite database.

---

## 📨 Invite the Bot

[👉 Invite Me](https://discord.com/oauth2/authorize?client_id=734971561878093844&scope=bot+applications.commands&permissions=8)

---

## ✨ Features

### 🎮 Economy & Games
- **Economy Commands**: `/balance`, `/bank`, `/daily`, `/steal`, `/roll`, `/shop`, `/stats`
- **Casino Games**: Play **Blackjack** and **Slots** with your virtual currency.
- **Fishing & Mining**: Interactive state-based systems with progression, cooldowns, and stats.
- **Steal Emote Commands**: Steal emotes from other servers

### 📊 Player Stats & History
- **Game Stats**: Track stats for your economy activities like mining, fishing, and gambling.
- **Valorant MMR & Stats**: View your **Valorant MMR history**, **match history**, and **player stats** using your stored Riot ID.

### 🛠️ Server Management
- **Guild Settings Commands**: Let admins set custom announcement channels for different bot events (e.g., patch notes, server updates).

### 🎥 Movie Library
- **Movie Commands**: Add movies to your server's movie list and browse your guild's entire movie catalog.

### 🕹️ Game Uploads
- **Steam Game Upload Commands**: Upload and list Steam game information and download links for your guild.

### 🤖 AI Chatbot
- **AI Chat Integration**: Chat with an AI directly inside your Discord server.

---

## 🗃️ Database

ButterBot Revamped uses **SQLite** with a clean schema-based table setup. The new database structure ensures faster data access and easier maintenance for developers.

---

## 🧱 Modular Cogs System

Every major feature (economy, casino, games, stats, Valorant, AI chat, movies, etc.) is separated into its own **Cog** for better readability, organization, and future expansion.

---

## Run Your Own Bot

Python 3.13 is required.

1. Clone the repository and enter it:
   ```bash
   git clone https://github.com/BrianCheung1/butterbotrevamped.git
   cd butterbotrevamped
   ```
2. Create a virtual environment and install the dependencies:
   ```bash
   py -3.13 -m venv .venv
   .venv\Scriptsctivate
   pip install -r requirements.txt
   ```
3. Copy `.env.example` to `.env` and fill in your bot token and other keys.
4. Run the bot:
   ```bash
   python main.py
   ```

## Development

Install the development tools as well:

```bash
pip install -r requirements-dev.txt
```

Before committing, check formatting, lint and tests:

```bash
ruff format .
ruff check .
pytest
```

`tests/test_cogs_load.py` loads every cog against a temporary database and checks
the full list of slash commands, so a change that breaks a cog or drops a command
fails the tests.

## Contributing
Contributions are welcome! Please fork the repository, create a new branch, and submit a pull request. Be sure to follow the coding standards and include tests for new features.

## License
This project is licensed under the MIT License


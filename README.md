# Food Tracker

A personal, self-hosted food and calorie tracker. Tracks calories, fat, carbs, protein, and sugar. Supports custom foods, multi-ingredient recipes with per-serving math, daily macro targets, meal-type tagging, favorites, weekly/monthly history, and lookup against the free USDA FoodData Central API.

Single user, runs locally via Docker.

## Quick start

1. Copy `.env.example` to `.env` and edit:

   ```bash
   cp .env.example .env
   ```

   Get a free USDA API key at <https://fdc.nal.usda.gov/api-key-signup.html> and put it in `FDC_API_KEY`. (You can also leave `DEMO_KEY` for very limited testing.)

2. Build and run:

   ```bash
   docker compose up --build
   ```

3. Open <http://localhost:8100>.

Data is persisted in the named Docker volume `food-tracker-data`. To back it up:

```bash
docker run --rm -v food-tracker-data:/data -v "$PWD":/out alpine cp /data/app.db /out/app.db.backup
```

## Security

This app has **no authentication**: anyone who can reach its port can read and change all of your data. Run it on your own machine or a trusted private network. If you want to reach it from elsewhere, put it behind something that adds a login (for example a reverse proxy with auth, Tailscale, or Cloudflare Access). Don't expose port 8100 directly to the internet.

Keep your USDA API key in `.env`, which is gitignored. Never commit it.

## Tests

```bash
docker compose run --rm app pip install -e .[dev]
docker compose run --rm app pytest
```

## Stack

- Python 3.12 + FastAPI + SQLModel
- Jinja2 templates + HTMX (no SPA, no build step)
- SQLite + Alembic migrations
- USDA FoodData Central API for food search

## License

[MIT](LICENSE)

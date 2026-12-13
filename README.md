# Food Tracker

A personal, self-hosted food and calorie tracker. Tracks calories, fat, carbs, protein, and sugar. Supports custom foods, multi-ingredient recipes with per-serving math, daily macro targets, a weight-loss planner that sets those targets for you, meal-type tagging, favorites, weekly/monthly history, and lookup against the free USDA FoodData Central API.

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

## Weight-loss plan

On **Targets**, enter a goal weight and goal date and the app sets your daily calorie and macro targets, recalculating them every Sunday. Log your weight on the **Today** page, ideally each morning.

How the target is worked out:

- Maintenance calories start from the Mifflin-St Jeor equation times your activity level. After two weeks of food logs and weigh-ins, the app also back-calculates what you actually burn from your intake and your smoothed weight trend, and leans on that more as data builds up (fully after four weeks of logs).
- Each week it plans a steady percentage loss from your current trend weight to the goal by the goal date. As your weight falls you burn less, so the target steps down over time.
- The pace is capped at 1% of body weight per week to protect muscle, and calories never go below 1,200 (women) or 1,500 (men). If the goal date needs a faster pace, the page shows when you'd get there at 1%.
- Protein is set per kilogram of goal weight (1.6 g by default), fat as a share of calories (30%), sugar capped at 10% of calories, and carbs fill the rest. All three are adjustable.
- Optional diet breaks put a week at maintenance after every few weeks of dieting; the other weeks run a slightly bigger deficit to stay on schedule.

The new target is saved automatically at your first visit each week. A target you set by hand overrides the plan until the following Sunday. This is a planning aid, not medical advice.

## Google Health sync (optional)

Entries you add, edit or remove here can be mirrored to the Google Health app as food logs (calories, fat, carbs, protein, sugar and meal), using the [Google Health API](https://developers.google.com/health). Entries logged for today use the time you logged them. Backdated entries use a typical time for the meal: breakfast 8:00, lunch 12:30, snack 15:00, dinner 18:30.

One-time setup:

1. In the [Google Cloud Console](https://console.cloud.google.com/), create a project and enable the **Google Health API**.
2. Under **Google Auth Platform**, set the audience to **External**, leave the app in **Testing**, and add your own Google account as a test user. Under Data Access, add the scope `https://www.googleapis.com/auth/googlehealth.nutrition.writeonly`.
3. Create an OAuth client of type **Web application** with the authorized redirect URI `http://localhost:8100/google/callback` (match your `APP_PORT`, and set `GOOGLE_REDIRECT_URI` if you change it).
4. Put the client ID and secret in `.env` as `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET`, then `docker compose up -d --build`.
5. Open **Sync** in the app and click **Connect Google Health**.

Things to know:

- Google treats all health scopes as restricted, so a personal app stays unverified. You'll see an "unverified app" warning when connecting; continue past it.
- Google expires sign-ins for apps in Testing mode after about 7 days. When that happens the app shows a **Reconnect** banner. Entries logged in the meantime are kept and upload when you reconnect.
- Google doesn't allow editing a manually entered food log, so changing an entry's servings deletes the old log in Google Health and creates a new one.
- Entries logged before you connected, or before you edited a food or recipe's macros, aren't re-sent automatically. Use **Sync this day** at the bottom of a day to upload that day again.
- Disconnecting leaves already-uploaded logs in Google Health.
- The Google sign-in token is stored in the app's SQLite database. Keep the app on a trusted network (see Security below).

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

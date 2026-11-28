# Street Mapper

Rate how attractive Brooklyn's streets are with one tap while you walk, then plan walks that favor the nice ones and see how much extra time each option adds.

- Runs on Cloudflare Workers (static assets + API) with D1 for ratings.
- Cloudflare Workers Builds deploys from GitHub: a push to `main` deploys production, a push to any other branch updates the shared preview.
- Street data © OpenStreetMap contributors, available under the Open Database License (ODbL).

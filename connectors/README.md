# Connectors (optional, outside the core)

Connectors make network calls. The core package (`src/know_your_rival`) never does, and a test
enforces that. A connector writes files on the user's machine; the core then reads those files.

Rules for every connector:
- Only for stores the user owns and has access to. Credentials come from environment variables,
  are never written to files in this repository, and are never printed.
- The connector stops on an access block (401, 403, 429) and reports it. It never retries around one.
- Requests are paced and paginated, and the connector writes raw JSON to a folder outside the repository.

Connectors:
- `shopify/fetch_orders.py`: reads orders from the Shopify Admin REST API for the user's own store.
  Shopify documents this API as legacy, and new public apps must use GraphQL. This connector has
  only been tested against a local fake server, not a live store.

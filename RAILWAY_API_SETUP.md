# Railway API deployment

## Start command

Railway must start the HTTP server, not `python main.py`:

```bash
uvicorn api_server:app --host 0.0.0.0 --port $PORT
```

The included `Procfile` contains the same command. Importing `api_server` does not import `main.py` or start the bot. The existing `runner.py` imports `main.py` only after an authenticated `POST /api/run` request.

## Railway Variables

Set these in Railway -> Service -> Variables:

- `API_ACCESS_KEY`: a long random secret required by all `/api/*` control routes.
- `CORS_ORIGINS`: comma-separated website origins, e.g. `https://example.com,https://www.example.com`.
- `GLORY_DATA_DIR`: optional writable data directory. Defaults to `./data`.

Do not put a Railway personal API token in the request. This service controls the bot process in the current Railway service; it does not create or deploy Railway services, so a Railway API token is not needed.

## Routes

- `GET /` or `GET /health`: public health check.
- `POST /api/run`: start a session; returns HTTP 202 and a `job_id`.
- `GET /api/status/{job_id}?since=0`: poll status and logs.
- `POST /api/stop/{job_id}`: stop the active session.

Only one engine session can run in a single process at a time. The engine uses process-wide state and shared account/cache files, so concurrent per-user engine sessions are deliberately rejected with HTTP 409. Job history is in memory and is lost when Railway restarts the service.

## Request body

```json
{
  "guild_id": "123456789",
  "bot_count": 4,
  "region": "BD",
  "accounts": [],
  "name": "MHX",
  "bio": "[b][c][00ffff]MY WEB MHX TOOLS",
  "session_min": 35
}
```

Set `accounts` to an empty array to let the existing guest-account flow run, or supply at least `bot_count` accounts:

```json
"accounts": [
  {"uid": "ACCOUNT_UID", "password": "ACCOUNT_PASSWORD", "region": "BD"}
]
```

The API never returns account passwords in status or logs. Do not submit Railway personal tokens or other unrelated secrets.

## Website fetch example

```javascript
const RAILWAY_URL = "https://YOUR-SERVICE.up.railway.app";

async function startBotSession(apiAccessKey, requestBody) {
  const response = await fetch(`${RAILWAY_URL}/api/run`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-API-Key": apiAccessKey
    },
    body: JSON.stringify(requestBody)
  });

  const result = await response.json();
  if (!response.ok) throw new Error(result.detail || "Could not start session");
  return result.job_id;
}

async function pollBotJob(apiAccessKey, jobId, since = 0) {
  const url = new URL(`${RAILWAY_URL}/api/status/${jobId}`);
  url.searchParams.set("since", String(since));
  const response = await fetch(url, {
    headers: { "X-API-Key": apiAccessKey }
  });
  const result = await response.json();
  if (!response.ok) throw new Error(result.detail || "Could not read job status");
  return result;
}

// Example:
// const jobId = await startBotSession(apiKey, {
//   guild_id: "123456789",
//   bot_count: 4,
//   region: "BD",
//   accounts: [],
//   name: "MHX",
//   bio: "[b][c][00ffff]MY WEB MHX TOOLS",
//   session_min: 35
// });
// const update = await pollBotJob(apiKey, jobId);
```

**Security:** `API_ACCESS_KEY` is a server secret. A key placed in public browser JavaScript can be copied by visitors. For a public website, have your website backend authenticate each user and proxy these calls to Railway; do not expose the Railway service key in shipped frontend code. The CORS allowlist is not authentication.

## Dependency compatibility

`protobuf>=6.30,<7` supplies the internal builder and matches the protobuf generation baseline used by the project. The `blackboxprotobuf` package is used for raw protobuf decoding; its PyPI metadata does not declare a protobuf runtime dependency. Keep the previously repaired snake_case `_pb2.py` modules and legacy import shims in the project root.

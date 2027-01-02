# Crati.Co frontend

React frontend for Crati.Co (Create React App, React 19, React Router 7).

See the root [README.en.md](../README.en.md) and [CONTRIBUTING.md](../CONTRIBUTING.md) for full setup. `AGENTS.md` in this folder covers frontend conventions and the UI preview workflow.

## Commands

Run from `frontend/`:

```bash
npm start
CI=true npm test -- --watchAll=false
npm run build
npm run lint:theme
npm run lint:fonts
npm run lint:csp
npm run lint:css-vars
npm run lint:i18n
npm run e2e
```

## Configuration

`REACT_APP_API_URL` sets the API base URL in `.env` (see `.env.example`). Auth mode comes from the backend `/api/system/config/auth/` endpoint at runtime.

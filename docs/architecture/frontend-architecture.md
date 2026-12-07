# Frontend Architecture

The frontend is a React 19, strict-TypeScript Vite application using React Router, TanStack Query, Zustand, Tailwind CSS, and Motion.

## Structure

- `src/app/` and `src/routes/` contain application composition and route guards.
- `src/layouts/` contain authentication and workspace layouts.
- `src/pages/` contain route-level pages.
- `src/features/auth/` contains authentication initialization.
- `src/api/` contains the centralized fetch client.
- `src/stores/` contains Zustand session state.
- `src/components/ui/` contains reusable controls and cards.
- `src/types/` contains API/shared contracts.
- `src/test/` contains Vitest and React Testing Library tests.

## Routes

Public routes are `/login`, `/register`, `/forgot-password`, and `/reset-password`. Protected workspace routes require an initialized authenticated user and are grouped under the application layout.

Decision creation, history, and detail routes use the authenticated decision API. Drafts can be edited, submitted records are read-only, and dashboard counts come from persisted records. Draft decision details link to the deterministic `/decisions/:decisionId/understanding` review page, which uses the authenticated understanding API and does not fabricate analysis. The Knowledge Base page uploads and lists owner-scoped documents and datasets, displays actual processing outcomes, and attaches processed files to draft decisions. Future intelligence routes remain marked as not implemented and do not fabricate records or analytics.

## Protected pages

`ProtectedRoute` redirects unauthenticated users to `/login`. `PublicOnlyRoute` redirects authenticated users away from login and registration. These are usability guards; backend authorization remains authoritative.

## Session management

The access token exists only in memory through `setAccessToken`. It is never written to localStorage or sessionStorage. Refresh credentials use an HttpOnly cookie and are sent with `credentials: "include"`.

The auth provider attempts one refresh at startup, then fetches `/auth/me`. Failed refresh clears the in-memory user. API 401 responses trigger a single centralized refresh promise and retry the original request. Logout calls the server and clears access state.

CSRF state uses the readable `dm_csrf` cookie and `X-CSRF-Token` header for refresh/logout and login-registered state-changing auth calls. Production must use HTTPS and secure cookies.

## Appearance

The light/dark preference is stored locally in the browser under `decisionmind-theme`; it is not account data and is never sent to the API. A small inline bootstrap in `index.html` applies the stored preference before the application renders. Settings provides the accessible theme selector, while CSS variables in `src/index.css` define the palette and adapt the existing dark-first components.

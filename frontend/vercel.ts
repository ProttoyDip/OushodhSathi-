import { deploymentEnv, routes, type VercelConfig } from "@vercel/config/v1";

// /api/* goes to the Render API through the site's own address (first-party sign-in cookie), carrying the origin
// secret the API checks. Both values come from this Vercel project's environment (pilot or demo API), and
// next.config.ts stops the build when either is missing.
// Vercel only accepts a requestHeaders transform in the `routes` format, and rejects `headers` on that same route,
// so nothing else rides on it. API answers are never cached: the API sends Cache-Control: private, no-store on
// every response (backend/app/edge.py) and Vercel follows the origin's Cache-Control by default.
// `npm run check:vercel` validates this file before a push.
export const config: VercelConfig = {
  routes: [
    routes.rewrite("/api/(.*)", `${deploymentEnv("API_ORIGIN")}/$1`, {
      requestHeaders: { "x-origin-secret": deploymentEnv("ORIGIN_SECRET") },
    }),
  ],
};

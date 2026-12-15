import { deploymentEnv, routes, type Route, type VercelConfig } from "@vercel/config/v1";

// /api/* goes to the Render API through the site's own address (first-party sign-in cookie), carrying the origin
// secret the API checks. Both values come from this Vercel project's environment (pilot or demo API), and
// next.config.ts stops the build when either is missing.
// Vercel only accepts a requestHeaders transform in the `routes` format, never beside `rewrites` or `headers`,
// so the no-cache header rides on the same route.
export const config: VercelConfig = {
  routes: [
    {
      ...(routes.rewrite("/api/(.*)", `${deploymentEnv("API_ORIGIN")}/$1`, {
        requestHeaders: { "x-origin-secret": deploymentEnv("ORIGIN_SECRET") },
      }) as Route),
      headers: { "x-vercel-enable-rewrite-caching": "0" }, // never cache API answers
    },
  ],
};

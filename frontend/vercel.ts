import { deploymentEnv, routes, type Rewrite, type VercelConfig } from "@vercel/config/v1";

// /api/* goes to the Render API through the site's own address (first-party sign-in cookie), carrying the origin
// secret the API checks. Both values come from this Vercel project's environment (pilot or demo API), and
// next.config.ts stops the build when either is missing.
export const config: VercelConfig = {
  rewrites: [
    // shortcut: @vercel/config 0.16 types a rewrite with requestHeaders as Route, though Vercel's vercel.ts docs
    // put exactly this in `rewrites`; drop the cast when the package types catch up.
    routes.rewrite("/api/(.*)", `${deploymentEnv("API_ORIGIN")}/$1`, {
      requestHeaders: { "x-origin-secret": deploymentEnv("ORIGIN_SECRET") },
    }) as Rewrite,
  ],
  headers: [routes.header("/api/(.*)", [{ key: "x-vercel-enable-rewrite-caching", value: "0" }])],
};

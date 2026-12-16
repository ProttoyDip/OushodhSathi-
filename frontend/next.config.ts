import type { NextConfig } from "next";
import createNextIntlPlugin from "next-intl/plugin";

const withNextIntl = createNextIntlPlugin("./src/i18n/request.ts");

// Where /api/* goes when NOT on Vercel (local work). On Vercel, vercel.ts routes /api/* to API_ORIGIN and adds
// the origin secret; this rewrite is then left out, so no path to the API exists without the secret.
const API = (process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000").replace(/\/$/, "");

// vercel.ts reads API_ORIGIN and ORIGIN_SECRET from the deployment at request time; an unset one stays a literal, so
// every /api call would fail on the deployed site. Fail the build instead.
if (process.env.VERCEL) {
  const missing = ["API_ORIGIN", "ORIGIN_SECRET"].filter((k) => !process.env[k]);
  if (missing.length) {
    throw new Error(`Set ${missing.join(" and ")} in this Vercel project's environment (see docs/DEPLOY.md).`);
  }
}
const isDev = process.env.NODE_ENV !== "production";

const csp = [
  "default-src 'self'",
  // inline: the theme and reveal scripts that must run before paint; eval only for the dev server
  `script-src 'self' 'unsafe-inline'${isDev ? " 'unsafe-eval'" : ""} https://va.vercel-scripts.com https://challenges.cloudflare.com`,
  "style-src 'self' 'unsafe-inline'",
  "img-src 'self' data: blob:",
  "font-src 'self' data:",
  `connect-src 'self' https://vitals.vercel-insights.com${isDev ? " ws:" : ""}`,  // the API is /api, same origin
  "frame-src https://challenges.cloudflare.com",  // Turnstile on /check, only when its site key is set
  "frame-ancestors 'none'",
  "base-uri 'self'",
  "form-action 'self'",
  "object-src 'none'",
].join("; ");

const securityHeaders = [
  { key: "Content-Security-Policy", value: csp },
  { key: "Strict-Transport-Security", value: "max-age=63072000; includeSubDomains" },
  { key: "X-Content-Type-Options", value: "nosniff" },
  { key: "X-Frame-Options", value: "DENY" },
  // the family key and the emergency token travel in URLs: never leak them to other sites
  { key: "Referrer-Policy", value: "no-referrer" },
  // camera for scanning strips, microphone for asking Sathi by voice; nothing else
  { key: "Permissions-Policy", value: "camera=(self), microphone=(self), geolocation=(), payment=(), usb=()" },
];

const nextConfig: NextConfig = {
  poweredByHeader: false,
  async headers() {
    return [{ source: "/:path*", headers: securityHeaders }];
  },
  async rewrites() {
    return process.env.VERCEL ? [] : [{ source: "/api/:path*", destination: `${API}/:path*` }];
  },
};

export default withNextIntl(nextConfig);

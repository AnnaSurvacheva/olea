import { randomBytes } from "node:crypto";
import { type NextRequest, NextResponse } from "next/server";
import { telegramOrigin } from "@/lib/server/origins";

export function proxy(request: NextRequest) {
  const nonce = randomBytes(18).toString("base64");
  const miniApp = telegramOrigin(request.headers.get("host"));
  const development = process.env.NODE_ENV === "development";
  const scripts = ["'self'", `'nonce-${nonce}'`, "'strict-dynamic'"];
  if (development) scripts.push("'unsafe-eval'");
  if (miniApp) scripts.push("https://telegram.org");
  const policy = [
    "default-src 'self'",
    `script-src ${scripts.join(" ")}`,
    "style-src 'self' 'unsafe-inline'",
    "img-src 'self' data: blob:",
    "font-src 'self'",
    development ? "connect-src 'self' ws: wss:" : "connect-src 'self'",
    "object-src 'none'",
    "base-uri 'none'",
    "form-action 'self'",
    miniApp ? "frame-ancestors https://web.telegram.org" : "frame-ancestors 'none'",
  ].join("; ");

  const headers = new Headers(request.headers);
  headers.set("Content-Security-Policy", policy);
  headers.set("x-olea-csp-nonce", nonce);
  const response = NextResponse.next({ request: { headers } });
  response.headers.set("Content-Security-Policy", policy);
  return response;
}

export const config = {
  matcher: [{
    source: "/((?!api/|_next/|favicon.ico|.*\\.(?:jpg|png|svg|webp|ico|woff2)$).*)",
    missing: [
      { type: "header", key: "next-router-prefetch" },
      { type: "header", key: "purpose", value: "prefetch" },
    ],
  }],
};

import { isIP } from "node:net";
import { NextRequest, NextResponse } from "next/server";
import { telegramOrigin } from "@/lib/server/origins";

const allowed: [string, RegExp][] = [
  ["POST", /^auth\/(login|register|refresh|logout|password-reset\/(request|confirm)|telegram\/(login|link))$/],
  ["GET", /^auth\/telegram\/link$/],
  ["DELETE", /^auth\/telegram\/link$/],
  ["GET", /^questions\/today$/],
  ["GET", /^users\/me(\/notification-settings)?$/],
  ["PATCH", /^users\/me(\/notification-settings)?$/],
  ["DELETE", /^users\/me$/],
  ["GET", /^entries(\/(calendar|[1-9][0-9]{0,9}))?$/],
  ["POST", /^entries$/],
  ["PATCH", /^entries\/[1-9][0-9]{0,9}$/],
  ["DELETE", /^entries\/[1-9][0-9]{0,9}$/],
  ["GET", /^mood(\/(aggregate|timeline))?$/],
  ["POST", /^mood$/],
  ["PATCH", /^mood\/[1-9][0-9]{0,9}$/],
  ["DELETE", /^mood\/[1-9][0-9]{0,9}$/],
];
const access = "olea_access";
const refresh = "olea_refresh";
const path = "/api/olea";
const cacheHeaders = { "Cache-Control": "no-store" };
const secure = process.env.NODE_ENV === "production" && process.env.OLEA_ALLOW_HTTP !== "1";
const cookie = {
  httpOnly: true,
  secure,
  sameSite: secure ? "none" as const : "lax" as const,
  partitioned: secure,
};

function failure(status: number, detail: string) {
  return NextResponse.json({ detail }, { status, headers: cacheHeaders });
}

function clearSession(response: NextResponse) {
  response.cookies.set(access, "", { ...cookie, path, maxAge: 0 });
  response.cookies.set(refresh, "", { ...cookie, path, maxAge: 0 });
  return response;
}

async function boundedBody(request: NextRequest) {
  const reader = request.body?.getReader();
  if (!reader) return "";
  const decoder = new TextDecoder();
  let length = 0;
  let text = "";
  while (true) {
    const chunk = await reader.read();
    if (chunk.done) return text + decoder.decode();
    length += chunk.value.byteLength;
    if (length > 65_536) {
      await reader.cancel();
      return null;
    }
    text += decoder.decode(chunk.value, { stream: true });
  }
}

async function forward(request: NextRequest, context: RouteContext<"/api/olea/[...route]">) {
  const route = (await context.params).route.join("/");
  const method = request.method;
  const accessToken = request.cookies.get(access)?.value;
  const refreshToken = request.cookies.get(refresh)?.value;

  if (method === "GET" && route === "session") {
    return NextResponse.json({ active: Boolean(accessToken || refreshToken) }, { headers: cacheHeaders });
  }
  if (!allowed.some(([verb, pattern]) => method === verb && pattern.test(route))) {
    return failure(404, "This page could not be found.");
  }
  if (method !== "GET") {
    const host = request.headers.get("host");
    const origin = telegramOrigin(host) || process.env.OLEA_APP_ORIGIN ||
      (host && (secure ? "https://" : "http://") + host);
    if (!origin || request.headers.get("origin") !== origin || request.headers.get("sec-fetch-site") === "cross-site") {
      return failure(403, "This request did not originate in Olea.");
    }
  }

  const sessionAction = route === "auth/refresh" || route === "auth/logout";
  if (sessionAction && !refreshToken) {
    return route === "auth/logout"
      ? clearSession(NextResponse.json({}, { headers: cacheHeaders }))
      : clearSession(failure(401, "Please sign in again."));
  }
  const isPublicAuth = route.startsWith("auth/") && route !== "auth/telegram/link";
  if (!isPublicAuth && !accessToken) return failure(401, "Please sign in again.");

  const headers = new Headers({ Accept: "application/json" });
  if (accessToken && !isPublicAuth) headers.set("Authorization", "Bearer " + accessToken);
  const ipHeader = process.env.OLEA_TRUSTED_CLIENT_IP_HEADER;
  const clientIp = ipHeader && request.headers.get(ipHeader);
  if (clientIp && isIP(clientIp)) headers.set("X-Forwarded-For", clientIp);
  const idempotencyKey = request.headers.get("Idempotency-Key");
  if (idempotencyKey) headers.set("Idempotency-Key", idempotencyKey);

  let body: string | undefined;
  if (sessionAction) {
    body = JSON.stringify({ refresh_token: refreshToken });
  } else if (method === "POST" || method === "PATCH" ||
    (method === "DELETE" && (route === "users/me" || route === "auth/telegram/link"))) {
    if (!request.headers.get("content-type")?.startsWith("application/json")) {
      return failure(415, "This request requires JSON.");
    }
    const incoming = await boundedBody(request).catch(() => undefined);
    if (incoming === null) return failure(413, "This request is too large.");
    if (incoming === undefined) return failure(400, "This request could not be read.");
    body = incoming;
  }
  if (body) headers.set("Content-Type", "application/json");

  try {
    const base = (process.env.OLEA_API_URL || "http://127.0.0.1:8000").replace(/\/+$/, "");
    const upstream = await fetch(base + "/" + route + request.nextUrl.search, {
      method, headers, body, cache: "no-store", redirect: "error", signal: AbortSignal.timeout(12_000),
    });
    const responseHeaders = new Headers(cacheHeaders);
    for (const name of ["content-type", "retry-after", "x-error-code", "x-request-id"]) {
      const value = upstream.headers.get(name);
      if (value) responseHeaders.set(name, value);
    }
    const createsSession = ["auth/login", "auth/refresh", "auth/telegram/login"].includes(route);
    if (upstream.ok && createsSession) {
      const tokens = await upstream.json();
      if (typeof tokens.access_token !== "string" || typeof tokens.refresh_token !== "string" || !Number.isSafeInteger(tokens.expires_in)) {
        return failure(502, "Olea received an invalid session response.");
      }
      const response = NextResponse.json({}, { headers: responseHeaders });
      response.cookies.set(access, tokens.access_token, { ...cookie, path, maxAge: tokens.expires_in });
      response.cookies.set(refresh, tokens.refresh_token, {
        ...cookie, path, maxAge: Number(process.env.OLEA_REFRESH_TTL_SECONDS || 2_592_000),
      });
      return response;
    }
    if (upstream.ok && (route === "auth/logout" || (route === "users/me" && method === "DELETE"))) {
      return clearSession(new NextResponse(null, { status: 204, headers: responseHeaders }));
    }
    const response = new NextResponse(upstream.body, { status: upstream.status, headers: responseHeaders });
    return route === "auth/refresh" && upstream.status === 401 ? clearSession(response) : response;
  } catch {
    return failure(503, "Olea can’t reach the server right now. Try again in a moment.");
  }
}

export const GET = forward;
export const POST = forward;
export const PATCH = forward;
export const DELETE = forward;

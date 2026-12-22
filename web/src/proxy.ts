import { NextRequest, NextResponse } from "next/server";

/**
 * Per-request Content-Security-Policy (Next.js "proxy", formerly middleware).
 *
 * Scripts: only same-origin files and scripts carrying this request's random nonce may run, and 'strict-dynamic'
 * lets those trusted scripts load their own chunks. Injected inline scripts and third-party script hosts are blocked.
 * Styles: 'unsafe-inline' is kept because the pages use React `style={{...}}` props (inline style attributes cannot
 * carry a nonce). Style injection is a much weaker attack than script injection; remove it when the inline styles
 * move to CSS classes.
 * connect-src 'self': the browser only talks to this origin (/api/* is proxied to the API), so a compromised
 * script cannot send data elsewhere.
 * 'upgrade-insecure-requests' is deliberately omitted so the plain-http local Docker stack keeps working; enable
 * HSTS and HTTPS at the TLS-terminating proxy in production (see docs/SECURITY_REVIEW.md).
 */
export function proxy(request: NextRequest) {
  const nonce = Buffer.from(crypto.randomUUID()).toString("base64");
  const isDev = process.env.NODE_ENV === "development";
  const csp = [
    "default-src 'self'",
    `script-src 'self' 'nonce-${nonce}' 'strict-dynamic'${isDev ? " 'unsafe-eval'" : ""}`,
    "style-src 'self' 'unsafe-inline'",
    "img-src 'self' data: blob:",
    "font-src 'self'",
    "connect-src 'self'",
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self'",
    "frame-ancestors 'none'",
  ].join("; ");

  const requestHeaders = new Headers(request.headers);
  requestHeaders.set("x-nonce", nonce);
  requestHeaders.set("Content-Security-Policy", csp);

  const response = NextResponse.next({ request: { headers: requestHeaders } });
  response.headers.set("Content-Security-Policy", csp);
  return response;
}

export const config = {
  // Skip the API (proxied to FastAPI), static assets and prefetches: they are not HTML documents.
  matcher: [
    {
      source: "/((?!api|_next/static|_next/image|favicon.ico|icon.svg).*)",
      missing: [
        { type: "header", key: "next-router-prefetch" },
        { type: "header", key: "purpose", value: "prefetch" },
      ],
    },
  ],
};

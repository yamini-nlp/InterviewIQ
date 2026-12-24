import type { NextRequest } from "next/server";

export function clientIpHeaders(request: NextRequest): Record<string, string> {
  const secret = process.env.PROXY_SHARED_SECRET;
  const hops = Number(process.env.FRONTEND_PROXY_HOPS ?? "1");
  if (!secret || !Number.isInteger(hops) || hops < 1) return {};
  const chain = (request.headers.get("x-forwarded-for") || "")
    .split(",")
    .map((part) => part.trim())
    .filter(Boolean);
  const clientIp = chain[chain.length - hops];
  return clientIp ? { "x-proxy-secret": secret, "x-client-ip": clientIp } : {};
}

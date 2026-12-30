import { forwardReadiness } from "@/lib/readiness-bridge";

export const dynamic = "force-dynamic";

export function GET(request: Request) {
  return forwardReadiness(request);
}

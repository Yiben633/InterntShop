import { forwardLogout } from "@/lib/session-bridge";

export const runtime = "nodejs";

export async function POST(request: Request) {
  return forwardLogout(request);
}

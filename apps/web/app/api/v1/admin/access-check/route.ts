import { forwardPrivateRead } from "@/lib/session-bridge";

export const runtime = "nodejs";

export async function GET(request: Request) {
  return forwardPrivateRead(request, "admin/access-check");
}

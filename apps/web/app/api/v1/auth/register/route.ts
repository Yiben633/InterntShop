import { forwardAuthPost } from "@/lib/registration-bridge";

export const runtime = "nodejs";

export async function POST(request: Request) {
  return forwardAuthPost(request, "register");
}

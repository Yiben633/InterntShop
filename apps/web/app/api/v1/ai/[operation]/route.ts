// Optional same-origin bridge for the two local demo calls. The API does not
// accept cross-origin browser requests. Never forward cookies or credentials.
export async function POST(
  request: Request,
  { params }: { params: Promise<{ operation: string }> },
) {
  const { operation } = await params;
  if (operation !== "intent" && operation !== "recommendations") {
    return new Response(null, { status: 404 });
  }

  const port = process.env.INTENTSHOP_DEMO_PORT;
  const unavailable = () => Response.json({ error: { retryable: true } }, { status: 503 });
  if (!port || !/^[1-9]\d{0,4}$/.test(port) || Number(port) > 65535) return unavailable();

  const host = request.headers.get("host");
  if (
    !host ||
    !/^(127\.0\.0\.1|localhost)(:\d+)?$/.test(host) ||
    request.headers.get("origin") !== `http://${host}`
  ) {
    return new Response(null, { status: 403 });
  }
  if (request.headers.get("content-type")?.split(";")[0].trim() !== "application/json") {
    return new Response(null, { status: 415 });
  }

  try {
    const response = await fetch(`http://127.0.0.1:${port}/api/v1/ai/${operation}`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: await request.text(),
      signal: request.signal,
      redirect: "error",
      cache: "no-store",
    });
    return new Response(response.body, {
      status: response.status,
      headers: { "content-type": "application/json", "cache-control": "no-store" },
    });
  } catch {
    return unavailable();
  }
}

import type { IncomingMessage } from "node:http";

export function requestMethod(request: IncomingMessage): string | undefined {
  return request.method;
}

const BASE_ORIGIN = "https://intentshop.invalid";

function hasControlCharacter(value: string) {
  return Array.from(value).some((character) => {
    const code = character.charCodeAt(0);
    return code < 0x20 || code === 0x7f;
  });
}

export function safeReturnTo(value: unknown): string {
  if (
    typeof value !== "string" ||
    !value.startsWith("/") ||
    value.startsWith("//") ||
    value.includes("\\") ||
    hasControlCharacter(value)
  ) {
    return "/";
  }

  try {
    const target = new URL(value, BASE_ORIGIN);
    // Removing dot segments can turn a local path into a network-path reference.
    if (
      target.origin !== BASE_ORIGIN ||
      target.pathname.startsWith("//") ||
      /^\/login\/?$/.test(target.pathname)
    ) {
      return "/";
    }
    return `${target.pathname}${target.search}${target.hash}`;
  } catch {
    return "/";
  }
}

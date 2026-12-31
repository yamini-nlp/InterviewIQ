export function cleanText(text?: string | null): string {
  return (text || "")
    .replace(/^[ \t]*```[\w+-]*[ \t]*$\n?/gm, "")
    .replace(/\*\*(?=\S)([^\n]+?)(\S)\*\*/g, "$1$2")
    .replace(/\*{4,}/g, "")
    .replace(/^[ \t]*#{2,6}[ \t]+/gm, "")
    .replace(/`([^`\n]+)`/g, "$1")
    .trim();
}

const CJK_CHAR = /[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]/;

function escapeText(value: string): string {
  return value.replace(/([%#$&_{}])/g, "\\$1");
}

/** Keep CJK labels and parameter placeholders renderable by KaTeX. */
export function latexSafe(value: unknown): string {
  const source = String(value == null ? "" : value).replace(/(^|[^\\])\$/g, "$1\\$");
  let out = "";
  let depth = 0;
  let index = 0;
  while (index < source.length) {
    if (source.startsWith("\\text{", index)) {
      depth += 1;
      out += "\\text{";
      index += 6;
      continue;
    }
    const character = source[index];
    if (character === "{") {
      if (depth) depth += 1;
      out += character;
      index += 1;
      continue;
    }
    if (character === "}") {
      if (depth) depth -= 1;
      out += character;
      index += 1;
      continue;
    }
    if (CJK_CHAR.test(character)) {
      let run = "";
      while (index < source.length && CJK_CHAR.test(source[index])) {
        run += source[index];
        index += 1;
      }
      out += depth > 0 ? escapeText(run) : `\\text{${escapeText(run)}}`;
      continue;
    }
    out += character;
    index += 1;
  }
  return out;
}

import { DictionaryConfig } from "../types/stock";

function levenshtein(a: string, b: string): number {
  if (a === b) return 0;
  if (!a.length) return b.length;
  if (!b.length) return a.length;

  const prev = Array.from({ length: b.length + 1 }, (_, i) => i);
  for (let i = 1; i <= a.length; i++) {
    let diag = prev[0];
    prev[0] = i;
    for (let j = 1; j <= b.length; j++) {
      const temp = prev[j];
      const cost = a[i - 1] === b[j - 1] ? 0 : 1;
      prev[j] = Math.min(prev[j] + 1, prev[j - 1] + 1, diag + cost);
      diag = temp;
    }
  }
  return prev[b.length];
}

const CPU_TIER_RE =
  /(?<![a-z0-9-])(?:(?:core[\s-]+)?ultra[\s-]+|core[\s-]+(?:i)?|ryzen(?:\s+ai)?[\s-]+|[ir])([3579])(?:(-)(?=[a-z0-9])|-(?=$|[^a-z0-9])|(?=$|[^a-z0-9.]))/gi;

export function normalizeQuery(
  query: string,
  dictionary?: DictionaryConfig
): string {
  let text = query.toLowerCase().replace(/[™®]/g, "").trim();
  if (!text) return "";

  if (dictionary?.phraseReplacements) {
    const phrases = Object.keys(dictionary.phraseReplacements).sort(
      (a, b) => b.length - a.length
    );
    for (const src of phrases) {
      const escaped = src.toLowerCase().replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
      text = text.replace(
        new RegExp(`\\b${escaped}\\b`, "g"),
        dictionary.phraseReplacements[src].toLowerCase()
      );
    }
  }

  text = text.replace(
    CPU_TIER_RE,
    (_m, tier: string, sep?: string) => `cpu-tier-${tier}${sep ? " " : ""}`
  );

  const tokens = text.match(/[a-z0-9.\-+"]+/g) ?? [];
  return tokens
    .map((tok) => {
      const afterTypo = dictionary?.typos?.[tok] ?? tok;
      return dictionary?.synonyms?.[afterTypo] ?? afterTypo;
    })
    .join(" ");
}

export function fuzzyMatchScore(
  query: string,
  itemNo: string,
  normalizedDescription: string,
  rawDescription: string,
  dictionary?: DictionaryConfig
): number {
  const rawQ = query.trim().toLowerCase();
  if (!rawQ) return 100;

  if (
    itemNo.toLowerCase().includes(rawQ) ||
    rawDescription.toLowerCase().includes(rawQ)
  ) {
    return 100;
  }

  const normQ = normalizeQuery(rawQ, dictionary);
  if (!normQ) return 100;
  if (normalizedDescription.includes(normQ)) return 95;

  const queryTokens = normQ.split(/\s+/).filter(Boolean);
  const descTokens = normalizedDescription.split(/\s+/).filter(Boolean);
  if (descTokens.length === 0) return 0;

  const brandSet = new Set(
    (dictionary?.brandTokens ?? []).map((b) => b.toLowerCase())
  );

  let totalScore = 0;
  for (const qt of queryTokens) {
    let bestTokenScore = 0;
    const maxDist = qt.length >= 7 ? 2 : qt.length >= 4 ? 1 : 0;

    for (const dt of descTokens) {
      if (dt === qt) {
        bestTokenScore = 100;
        break;
      }
      if (dt.includes(qt)) {
        bestTokenScore = Math.max(bestTokenScore, 90);
        continue;
      }
      if (
        !qt.startsWith("cpu-tier-") &&
        !brandSet.has(qt) &&
        maxDist > 0 &&
        Math.abs(dt.length - qt.length) <= maxDist
      ) {
        const dist = levenshtein(qt, dt);
        if (dist <= maxDist) {
          const score = Math.round(((qt.length - dist) / qt.length) * 85);
          bestTokenScore = Math.max(bestTokenScore, score);
        }
      }
    }

    if (bestTokenScore === 0) return 0;
    totalScore += bestTokenScore;
  }

  return Math.round(totalScore / queryTokens.length);
}

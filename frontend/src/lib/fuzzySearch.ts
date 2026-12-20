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
  /(?<![a-z0-9-])(?:(?:core[\s-]+)?ultra[\s-]+|core[\s-]+(?:i)?|ryzen(?:\s+ai)?[\s-]+|ci|[ir])([3579])(?:(-)(?=[a-z0-9])|-(?=$|[^a-z0-9])|(?=$|[^a-z0-9.]))/gi;
const USB3_RE = /\busb\s+3(?:\.0)?(?!\s*(?:in|port|pack|way|\d))/gi;
const NET_GIGABIT_RE = /(?<![a-z0-9/])10\/100\/1000(?:\s*mbps)?(?![a-z0-9/])/gi;
const NET_FAST_RE = /(?<![a-z0-9/])10\/100(?:\s*mbps)?(?![a-z0-9/])/gi;
const COLOR_SUFFIX_RE = /^([a-z0-9]*(?:[a-z]\d|\d[a-z])[a-z0-9]*)-(?:bk|blk|wh|wht|c|m|y)$/i;
const MS_NON_MOUSE_PREV = new Set(["mprt", "gtg", "stereo", "mono", "uc"]);
const MS_NON_MOUSE_NEXT = new Set([
  "office",
  "365",
  "microsoft",
  "win",
  "windows",
  "win11pro",
  "win11home",
  "win10pro",
  "w11p",
  "w11h",
  "w10p",
  "11pro",
  "11home",
  "11p",
  "11h",
  "teams",
  "project",
  "visio",
  "dos",
  "sql",
  "server",
  "azure",
  "word",
  "excel",
  "outlook",
]);

type CompiledPhraseRule = { regex: RegExp; lookup: Record<string, string> };

const phraseRulesCache = new WeakMap<Record<string, string>, CompiledPhraseRule | null>();

function getCompiledPhraseRule(
  phraseReplacements: Record<string, string>
): CompiledPhraseRule | null {
  if (phraseRulesCache.has(phraseReplacements)) {
    return phraseRulesCache.get(phraseReplacements) ?? null;
  }

  const phrases = Object.keys(phraseReplacements)
    .filter(Boolean)
    .sort((a, b) => b.length - a.length);
  if (phrases.length === 0) {
    phraseRulesCache.set(phraseReplacements, null);
    return null;
  }

  const lookup: Record<string, string> = {};
  const escaped = phrases.map((src) => {
    const low = src.toLowerCase();
    lookup[low] = phraseReplacements[src].toLowerCase();
    return low.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  });
  const rule: CompiledPhraseRule = {
    regex: new RegExp(`(?<![a-z0-9])(?:${escaped.join("|")})(?![a-z0-9])`, "g"),
    lookup,
  };
  phraseRulesCache.set(phraseReplacements, rule);
  return rule;
}

export function normalizeQuery(query: string, dictionary?: DictionaryConfig): string {
  const lowered = query.toLowerCase();
  if (!lowered.trim()) return "";

  const typos = dictionary?.typos ?? {};
  const synonyms = dictionary?.synonyms ?? {};

  // Fix single-word typos before phrase replacement so phrases like "usb to lightninng" match
  const preTokens = lowered.match(/[a-z0-9.\-+"]+|[^a-z0-9.\-+"]+/g) ?? [];
  let text = preTokens.map((t) => typos[t] ?? t).join("");
  text = text.replace(/\bug-(\d+)\b/g, "ugreen $1");
  // Normalize inch variants (e.g. 27'', 27 inch, 15.6 inches, 13-inch) -> 27"
  text = text.replace(/(\d+(?:\.\d+)?)(?:\s+|-)?(?:''|inch(?:es)?\b)/g, '$1"');
  // Normalize spaced units (e.g. "2 m" -> "2m", "15 m" -> "15m", "65 w" -> "65w", "1 ms" -> "1ms")
  text = text.replace(/\b(\d+(?:\.\d+)?)\s+(mb|gb|tb|m|cm|mm|w|v|mah|ms)\b/g, "$1$2");
  // Normalize stray leading dot on storage sizes (.500gb -> 500gb) and leading zeros (05m -> 5m)
  text = text.replace(/(?<!\d)\.(\d+(?:mb|gb|tb)\b)/g, "$1");
  text = text.replace(/(?<![\d.])\b0+(\d+(?:\.\d+)?(?:mb|gb|tb|m|cm|mm|w|v|mah|"))/g, "$1");
  text = text.replace(/[™®]/g, "").trim();

  if (dictionary?.phraseReplacements) {
    const rule = getCompiledPhraseRule(dictionary.phraseReplacements);
    if (rule) {
      text = text.replace(rule.regex, (m) => rule.lookup[m] ?? m);
    }
  }

  text = text.replace(NET_GIGABIT_RE, "gigabit");
  text = text.replace(NET_FAST_RE, "fast-ethernet");
  text = text.replace(USB3_RE, "usb3");
  text = text.replace(
    CPU_TIER_RE,
    (_m, tier: string, sep?: string) => `cpu-tier-${tier}${sep ? " " : ""}`
  );

  const rawTokens = (text.match(/[a-z0-9.\-+"]+/g) ?? []).filter((t) => /[a-z0-9]/.test(t));
  const normalized: string[] = [];
  for (let i = 0; i < rawTokens.length; i++) {
    let tok = typos[rawTokens[i]] ?? rawTokens[i];
    const cm = COLOR_SUFFIX_RE.exec(tok);
    if (cm) {
      tok = typos[cm[1]] ?? cm[1];
    }
    if (tok === "ms") {
      const prev = normalized.length > 0 ? normalized[normalized.length - 1] : "";
      const next = i + 1 < rawTokens.length ? rawTokens[i + 1] : "";
      const blockedPrev = Boolean(prev && (/^\d/.test(prev) || MS_NON_MOUSE_PREV.has(prev)));
      const blockedNext = MS_NON_MOUSE_NEXT.has(next) && prev !== "keyboard" && prev !== "kb";
      if (!blockedPrev && !blockedNext) {
        tok = "mouse";
      }
    } else {
      tok = synonyms[tok] ?? tok;
    }
    normalized.push(tok);
  }
  return normalized.join(" ");
}

export interface PreparedSearchQuery {
  rawQ: string;
  normQ: string;
  queryTokens: string[];
  brandSet: Set<string>;
}

/**
 * Precompute normalized query tokens and brand token Set once per search
 * term instead of per catalog item during filtering.
 */
export function prepareSearchQuery(
  query: string,
  dictionary?: DictionaryConfig
): PreparedSearchQuery {
  const rawQ = query.trim().toLowerCase();
  if (!rawQ) {
    return {
      rawQ: "",
      normQ: "",
      queryTokens: [],
      brandSet: new Set<string>(),
    };
  }
  const normQ = normalizeQuery(rawQ, dictionary);
  const queryTokens = normQ ? normQ.split(/\s+/).filter(Boolean) : [];
  const brandSet = new Set((dictionary?.brandTokens ?? []).map((b) => b.toLowerCase()));
  return { rawQ, normQ, queryTokens, brandSet };
}

export function fuzzyMatchScore(
  query: string,
  itemNo: string,
  normalizedDescription: string,
  rawDescription: string,
  dictionary?: DictionaryConfig,
  prepared?: PreparedSearchQuery
): number {
  const prep = prepared ?? prepareSearchQuery(query, dictionary);
  if (!prep.rawQ) return 100;

  if (
    itemNo.toLowerCase().includes(prep.rawQ) ||
    rawDescription.toLowerCase().includes(prep.rawQ)
  ) {
    return 100;
  }

  if (!prep.normQ) return 100;
  if (normalizedDescription.includes(prep.normQ)) return 95;

  const descTokens = normalizedDescription.split(/\s+/).filter(Boolean);
  if (descTokens.length === 0) return 0;

  let totalScore = 0;
  for (const qt of prep.queryTokens) {
    let bestTokenScore = 0;
    const hasDigit = /\d/.test(qt);
    const maxDist = hasDigit ? 0 : qt.length >= 7 ? 2 : qt.length >= 4 ? 1 : 0;

    for (const dt of descTokens) {
      if (dt === qt) {
        bestTokenScore = 100;
        break;
      }
      if (qt.length > 3 && dt.includes(qt)) {
        bestTokenScore = Math.max(bestTokenScore, 90);
        continue;
      }
      if (
        qt.length <= 3 &&
        new RegExp(`(?<![a-z0-9])${qt.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}(?![a-z0-9])`).test(dt)
      ) {
        bestTokenScore = Math.max(bestTokenScore, 90);
        continue;
      }
      if (
        !qt.startsWith("cpu-tier-") &&
        !prep.brandSet.has(qt) &&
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

  return Math.round(totalScore / prep.queryTokens.length);
}

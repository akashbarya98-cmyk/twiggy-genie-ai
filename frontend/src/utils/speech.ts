/** Strip markdown, JSON blocks, table dividers, symbols, and emojis so TTS reads naturally. */
export function stripForSpeech(text: string): string {
  return text
    // 1. Remove fenced code blocks and inline JSON objects
    .replace(/```[\s\S]*?```/g, " ")
    .replace(/\{[\s\S]*?\}/g, " ")
    // 2. Remove Markdown table divider lines
    .replace(/^\s*\|?[\s:-]+\|[\s|:-]*$/gm, " ")
    // 3. Convert Markdown links [label](url) -> label
    .replace(/\[([^\]]+)\]\([^)]+\)/g, "$1")
    // 4. Convert ₹ prices (e.g. ₹250, ₹2,000) into natural speech ("250 rupees", "2000 rupees")
    .replace(/₹\s*([\d,]+(?:\.\d+)?)/g, (_m, num: string) => `${num.replace(/,/g, "")} rupees`)
    // 5. Replace vertical bars and bullet/separator symbols with a clean comma pause
    .replace(/[|•·→—–]/g, ", ")
    // 6. Strip remaining Markdown formatting characters and emojis
    .replace(/[*_`#~>]/g, " ")
    .replace(/[\u{1F300}-\u{1FAFF}\u{2600}-\u{27BF}]/gu, "")
    // 7. Collapse repeated commas/spaces and trim
    .replace(/(?:\s*,\s*){2,}/g, ", ")
    .replace(/\s+/g, " ")
    .replace(/^[\s,]+|[\s,]+$/g, "")
    .trim();
}

export function speakText(text: string, lang: "en-IN" | "hi-IN" = "en-IN"): void {
  if (typeof window === "undefined" || !("speechSynthesis" in window)) return;
  const cleaned = stripForSpeech(text);
  if (!cleaned) return;
  window.speechSynthesis.cancel();
  const utterance = new SpeechSynthesisUtterance(cleaned);
  utterance.lang = lang;
  utterance.rate = 1.03;
  window.speechSynthesis.speak(utterance);
}

export function isSpeechRecognitionSupported(): boolean {
  if (typeof window === "undefined") return false;
  const w = window as unknown as Record<string, unknown>;
  return Boolean(w.SpeechRecognition || w.webkitSpeechRecognition);
}

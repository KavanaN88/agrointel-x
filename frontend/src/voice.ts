/** Browser speech helpers (Web Speech API). Nothing is sent to our server. Availability of a Kannada voice or Kannada recognition depends on the
 *  browser and operating system, so every function reports what it could not do instead of failing silently. */
type SR = { lang: string; interimResults: boolean; maxAlternatives: number; start(): void; stop(): void;
  onresult: ((e: { results: ArrayLike<ArrayLike<{ transcript: string }>> }) => void) | null; onerror: ((e: { error: string }) => void) | null; onend: (() => void) | null };
const Rec = (): (new () => SR) | null => {
  const w = window as unknown as { SpeechRecognition?: new () => SR; webkitSpeechRecognition?: new () => SR };
  return w.SpeechRecognition ?? w.webkitSpeechRecognition ?? null;
};
export const canListen = () => typeof window !== "undefined" && !!Rec();
export const canSpeak = () => typeof window !== "undefined" && "speechSynthesis" in window;
const tag = (lang: string) => (lang === "kn" ? "kn-IN" : "en-IN");

export type SpeakResult = "ok" | "no_voice" | "unsupported";
export function speak(text: string, lang: string): SpeakResult {
  if (!canSpeak()) return "unsupported";
  const voices = window.speechSynthesis.getVoices();
  const voice = voices.find((v) => v.lang.toLowerCase().replace("_", "-").startsWith(lang));
  if (lang === "kn" && !voice) return "no_voice";           // do not read Kannada text with an English voice: it would be unintelligible
  window.speechSynthesis.cancel();
  const u = new SpeechSynthesisUtterance(text);
  u.lang = tag(lang); if (voice) u.voice = voice; u.rate = 0.95;
  window.speechSynthesis.speak(u);
  return "ok";
}
export const stopSpeaking = () => { if (canSpeak()) window.speechSynthesis.cancel(); };

/** One utterance. Resolves with the text, or rejects with a short reason ("not-allowed", "no-speech", "language-not-supported", ...). */
export function listen(lang: string): Promise<string> {
  const R = Rec();
  return new Promise((resolve, reject) => {
    if (!R) return reject(new Error("unsupported"));
    const r = new R(); r.lang = tag(lang); r.interimResults = false; r.maxAlternatives = 1;
    let got = false;
    r.onresult = (e) => { got = true; resolve(e.results[0][0].transcript); };
    r.onerror = (e) => reject(new Error(e.error));
    r.onend = () => { if (!got) reject(new Error("no-speech")); };
    r.start();
  });
}

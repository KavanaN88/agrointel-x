import { useEffect, useRef } from "react";

/** Live level bars drawn from the real microphone signal. With no analyser (e.g. the browser recogniser owns the microphone) it draws nothing. */
export default function Waveform({ analyser, bars = 28 }: { analyser: AnalyserNode | null; bars?: number }) {
  const ref = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const cv = ref.current; if (!cv || !analyser) return;
    const g = cv.getContext("2d"); if (!g) return;
    const data = new Uint8Array(analyser.frequencyBinCount); let raf = 0;
    const draw = () => {
      analyser.getByteFrequencyData(data);
      const w = cv.width, h = cv.height; g.clearRect(0, 0, w, h); g.fillStyle = "#a3e635";
      const bw = w / bars;
      for (let i = 0; i < bars; i++) {
        const v = data[Math.floor((i / bars) * data.length * 0.6)] / 255; const bh = Math.max(3, v * h);
        g.fillRect(i * bw + 1, (h - bh) / 2, bw - 3, bh);
      }
      raf = requestAnimationFrame(draw);
    };
    raf = requestAnimationFrame(draw); return () => cancelAnimationFrame(raf);
  }, [analyser, bars]);
  if (!analyser) return null;
  return <canvas ref={ref} className="as-wave" width={280} height={36} role="img" aria-label="Microphone level" />;
}

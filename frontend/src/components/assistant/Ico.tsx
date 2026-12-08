const P: Record<string, string> = {
  mic: "M12 14a3 3 0 0 0 3-3V6a3 3 0 0 0-6 0v5a3 3 0 0 0 3 3Zm5-3a5 5 0 0 1-10 0M12 16v4M9 20h6",
  send: "M4 12 20 4l-4 16-4-7-8-1Z", stop: "M7 7h10v10H7z", clip: "M20 11l-8.5 8.5a5 5 0 0 1-7-7L13 4a3.5 3.5 0 0 1 5 5l-8.5 8.5a2 2 0 0 1-3-3L14 7",
  cam: "M4 8h3l2-2h6l2 2h3v11H4zM12 17a3.5 3.5 0 1 0 0-7 3.5 3.5 0 0 0 0 7Z", copy: "M9 9h10v11H9zM5 15V4h10",
  spk: "M4 9v6h4l5 4V5L8 9H4Zm12 0a4 4 0 0 1 0 6m2-9a7 7 0 0 1 0 12", pause: "M8 6v12M16 6v12", play: "M8 5v14l11-7Z",
  up: "M7 11v9H4v-9h3Zm0 0 4-7a2 2 0 0 1 2 2v4h6l-1.5 8H7", down: "M7 13V4H4v9h3Zm0 0 4 7a2 2 0 0 0 2-2v-4h6l-1.5-8H7",
  redo: "M20 5v6h-6M20 11a8 8 0 1 0-2.3 6", plus: "M12 5v14M5 12h14", menu: "M4 7h16M4 12h16M4 17h16", dl: "M12 4v11m-5-4 5 5 5-5M5 20h14",
  trash: "M5 7h14M10 7V4h4v3M7 7l1 13h8l1-13", edit: "M4 20h4L19 9l-4-4L4 16v4Z", x: "M6 6l12 12M18 6 6 18", doc: "M7 3h7l4 4v14H7zM14 3v5h4",
  wave: "M4 12v0M8 8v8M12 5v14M16 9v6M20 12v0", info: "M12 11v6M12 7v.5M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18Z",
};
export default function Ico({ n, s = 18 }: { n: keyof typeof P; s?: number }) {
  return <svg width={s} height={s} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d={P[n]} /></svg>;
}

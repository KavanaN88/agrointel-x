/** Decorative full-screen background for the signed-in app: real aerial farmland photograph + green grade +
 *  a light GIS/remote-sensing overlay. Purely visual (aria-hidden, no pointer events). The overlay shapes are
 *  illustrative styling, not data for any real farm. */
const PLOTS: { d: string; mx: number; my: number }[] = [
  { d: "M310 470 L470 440 L520 540 L350 580 Z", mx: 420, my: 515 },
  { d: "M980 300 L1130 280 L1170 372 L1010 392 Z", mx: 1075, my: 336 },
  { d: "M1180 610 L1330 590 L1370 690 L1210 715 Z", mx: 1275, my: 650 },
  { d: "M620 190 L740 175 L770 250 L650 268 Z", mx: 695, my: 222 },
];
export default function AppBackground() {
  return (
    <div className="appbg" aria-hidden="true">
      <div className="appbg-photo" />
      <div className="appbg-grade" />
      <svg className="appbg-gis" viewBox="0 0 1600 900" preserveAspectRatio="xMidYMid slice" focusable="false">
        <defs>
          <pattern id="abg-grid" width="80" height="80" patternUnits="userSpaceOnUse"><path d="M80 0H0V80" fill="none" stroke="#B7D96B" strokeWidth=".6" opacity=".16" /></pattern>
          <linearGradient id="abg-link" x1="0" x2="1"><stop offset="0" stopColor="#78B85A" stopOpacity=".0" /><stop offset=".5" stopColor="#B7D96B" stopOpacity=".5" /><stop offset="1" stopColor="#E5D7A0" stopOpacity=".0" /></linearGradient>
        </defs>
        <rect width="1600" height="900" fill="url(#abg-grid)" />
        <g fill="none" stroke="#E5D7A0" strokeWidth="1" opacity=".16">
          <path d="M-20 700 C 200 620 380 760 620 690 S 1000 560 1240 640 S 1520 700 1640 610" />
          <path d="M-20 740 C 220 670 400 800 640 735 S 1010 610 1250 690 S 1530 745 1640 660" />
          <path d="M-20 780 C 240 720 420 840 660 780 S 1020 660 1260 740 S 1540 790 1640 710" />
          <path d="M300 -10 C 380 120 300 220 420 330 S 640 420 700 520" />
          <path d="M340 -10 C 430 130 350 230 470 345 S 690 440 750 545" />
        </g>
        {PLOTS.map((p, i) => (
          <g key={i}>
            <path d={p.d} fill="#78B85A" fillOpacity=".10" stroke="#B7D96B" strokeWidth="1.6" strokeDasharray="7 6" opacity=".7" />
            <circle className="abg-ring" cx={p.mx} cy={p.my} r="9" fill="none" stroke="#B7D96B" strokeWidth="1.4" style={{ animationDelay: `${i * 0.9}s` }} />
            <circle cx={p.mx} cy={p.my} r="4.5" fill="#B7D96B" stroke="#123D2B" strokeWidth="1.5" />
          </g>
        ))}
        {/* data links to a cloud node */}
        <g fill="none" stroke="url(#abg-link)" strokeWidth="1.2" strokeDasharray="3 7">
          <path d="M420 515 C 600 300 1000 160 1440 120" /><path d="M695 222 C 900 150 1200 110 1440 120" />
          <path d="M1075 336 C 1200 250 1330 160 1440 120" /><path d="M1275 650 C 1420 480 1450 300 1440 120" />
        </g>
        <circle cx="1440" cy="120" r="6" fill="#E5D7A0" opacity=".85" /><circle className="abg-ring" cx="1440" cy="120" r="12" fill="none" stroke="#E5D7A0" strokeWidth="1.2" />
      </svg>
    </div>
  );
}

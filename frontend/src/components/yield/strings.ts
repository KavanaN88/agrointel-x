import { useT } from "../../i18n";

/** UI text for Harvest & Yield Intelligence, English + Kannada. The Kannada wording has not been reviewed by a native speaker. */
const S = {
  title: { en: "Harvest & Yield Intelligence", kn: "ಕೊಯ್ಲು ಮತ್ತು ಇಳುವರಿ ಬುದ್ಧಿಮತ್ತೆ" },
  sub: { en: "Track your harvest, understand your farm productivity and plan better for the next season.", kn: "ನಿಮ್ಮ ಕೊಯ್ಲನ್ನು ದಾಖಲಿಸಿ, ಜಮೀನಿನ ಉತ್ಪಾದಕತೆಯನ್ನು ಅರಿಯಿರಿ ಮತ್ತು ಮುಂದಿನ ಋತುವಿಗೆ ಉತ್ತಮ ಯೋಜನೆ ಮಾಡಿ." },
  honest: { en: "Everything here comes from harvests you entered. No AI yield prediction is running.", kn: "ಇಲ್ಲಿರುವುದೆಲ್ಲವೂ ನೀವು ನಮೂದಿಸಿದ ಕೊಯ್ಲಿನಿಂದ ಬಂದದ್ದು. ಯಾವುದೇ AI ಇಳುವರಿ ಮುನ್ಸೂಚನೆ ನಡೆಯುತ್ತಿಲ್ಲ." },
  cTotal: { en: "Total harvest", kn: "ಒಟ್ಟು ಕೊಯ್ಲು" }, cArea: { en: "Farm area", kn: "ಜಮೀನಿನ ವಿಸ್ತೀರ್ಣ" }, cAvg: { en: "Average productivity", kn: "ಸರಾಸರಿ ಉತ್ಪಾದಕತೆ" }, cRec: { en: "Harvest records", kn: "ಕೊಯ್ಲು ದಾಖಲೆಗಳು" },
  noRec: { en: "No records yet", kn: "ಇನ್ನೂ ದಾಖಲೆ ಇಲ್ಲ" }, awaiting: { en: "Awaiting harvest data", kn: "ಕೊಯ್ಲು ಮಾಹಿತಿಗೆ ಕಾಯುತ್ತಿದೆ" }, selFarm: { en: "Selected farm", kn: "ಆಯ್ದ ಜಮೀನು" },
  ha: { en: "hectares", kn: "ಹೆಕ್ಟೇರ್" }, acres: { en: "acres", kn: "ಎಕರೆ" }, kg: { en: "kg", kn: "ಕೆ.ಜಿ" }, quintal: { en: "quintals", kn: "ಕ್ವಿಂಟಾಲ್" }, tonne: { en: "tonnes", kn: "ಟನ್" },
  perHa: { en: "per hectare", kn: "ಪ್ರತಿ ಹೆಕ್ಟೇರ್‌ಗೆ" }, perAcre: { en: "per acre", kn: "ಪ್ರತಿ ಎಕರೆಗೆ" }, avgHelp: { en: "Total harvested ÷ total area", kn: "ಒಟ್ಟು ಕೊಯ್ಲು ÷ ಒಟ್ಟು ವಿಸ್ತೀರ್ಣ" },
  formTitle: { en: "Record your harvest", kn: "ನಿಮ್ಮ ಕೊಯ್ಲನ್ನು ದಾಖಲಿಸಿ" }, editTitle: { en: "Edit this harvest", kn: "ಈ ಕೊಯ್ಲನ್ನು ತಿದ್ದಿ" }, formSub: { en: "Enter just a few details. We calculate the productivity for you.", kn: "ಕೆಲವು ವಿವರಗಳನ್ನು ಮಾತ್ರ ನಮೂದಿಸಿ. ಉತ್ಪಾದಕತೆಯನ್ನು ನಾವು ಲೆಕ್ಕ ಮಾಡುತ್ತೇವೆ." },
  fFarm: { en: "Farm", kn: "ಜಮೀನು" }, fCrop: { en: "Crop", kn: "ಬೆಳೆ" }, fCropHelp: { en: "Taken from your farm. Change it if this harvest was a different crop.", kn: "ನಿಮ್ಮ ಜಮೀನಿನಿಂದ ತೆಗೆದದ್ದು. ಬೇರೆ ಬೆಳೆಯಾಗಿದ್ದರೆ ಬದಲಿಸಿ." },
  fQty: { en: "How much crop did you harvest?", kn: "ನೀವು ಎಷ್ಟು ಬೆಳೆ ಕೊಯ್ಲು ಮಾಡಿದಿರಿ?" }, fUnit: { en: "Unit", kn: "ಅಳತೆ" }, fDate: { en: "Harvest date", kn: "ಕೊಯ್ಲು ದಿನಾಂಕ" }, fSeason: { en: "Season", kn: "ಋತು" }, fYear: { en: "Year", kn: "ವರ್ಷ" },
  fSeasonHelp: { en: "Suggested from when this farm was planted. Change it if needed. Kharif: sown Jun–Sep, Rabi: Oct–Jan, Zaid: Feb–May.", kn: "ಈ ಜಮೀನು ನೆಟ್ಟ ಸಮಯದಿಂದ ಸೂಚಿಸಲಾಗಿದೆ. ಬೇಕಾದರೆ ಬದಲಿಸಿ. ಖರೀಫ್: ಜೂನ್–ಸೆಪ್ಟೆಂ, ರಬಿ: ಅಕ್ಟೋ–ಜನ, ಜೈದ್: ಫೆಬ್ರ–ಮೇ." },
  fArea: { en: "Farm area (from your farm record)", kn: "ಜಮೀನಿನ ವಿಸ್ತೀರ್ಣ (ನಿಮ್ಮ ಜಮೀನು ದಾಖಲೆಯಿಂದ)" }, fAreaHelp: { en: "To change the area, edit the farm itself.", kn: "ವಿಸ್ತೀರ್ಣ ಬದಲಿಸಲು ಜಮೀನನ್ನೇ ತಿದ್ದಿ." },
  fNotes: { en: "Notes (optional)", kn: "ಟಿಪ್ಪಣಿ (ಐಚ್ಛಿಕ)" }, save: { en: "Save harvest", kn: "ಕೊಯ್ಲು ಉಳಿಸಿ" }, update: { en: "Save changes", kn: "ಬದಲಾವಣೆ ಉಳಿಸಿ" }, cancel: { en: "Cancel", kn: "ರದ್ದುಮಾಡಿ" },
  calc: { en: "We calculate", kn: "ನಾವು ಲೆಕ್ಕ ಮಾಡಿದ್ದು" }, calcNote: { en: "Calculated from what you typed and your farm area.", kn: "ನೀವು ಟೈಪ್ ಮಾಡಿದ್ದು ಮತ್ತು ಜಮೀನಿನ ವಿಸ್ತೀರ್ಣದಿಂದ ಲೆಕ್ಕ ಮಾಡಲಾಗಿದೆ." },
  errQty: { en: "Enter a harvested quantity above 0.", kn: "0 ಕ್ಕಿಂತ ಹೆಚ್ಚಿನ ಕೊಯ್ಲು ಪ್ರಮಾಣ ನಮೂದಿಸಿ." }, errDate: { en: "Choose a harvest date that is not in the future.", kn: "ಭವಿಷ್ಯದ್ದಲ್ಲದ ಕೊಯ್ಲು ದಿನಾಂಕ ಆರಿಸಿ." }, errYear: { en: "Enter a valid year.", kn: "ಸರಿಯಾದ ವರ್ಷ ನಮೂದಿಸಿ." },
  saved: { en: "Harvest saved.", kn: "ಕೊಯ್ಲು ಉಳಿಸಲಾಗಿದೆ." }, updated: { en: "Changes saved.", kn: "ಬದಲಾವಣೆಗಳನ್ನು ಉಳಿಸಲಾಗಿದೆ." }, deleted: { en: "Harvest deleted.", kn: "ಕೊಯ್ಲು ಅಳಿಸಲಾಗಿದೆ." }, retry: { en: "Try again", kn: "ಮತ್ತೆ ಪ್ರಯತ್ನಿಸಿ" },
  confirmDel: { en: "Delete this harvest record? This cannot be undone.", kn: "ಈ ಕೊಯ್ಲು ದಾಖಲೆಯನ್ನು ಅಳಿಸಬೇಕೇ? ಇದನ್ನು ಹಿಂತಿರುಗಿಸಲಾಗದು." },
  emptyT: { en: "Your harvest journey starts here!", kn: "ನಿಮ್ಮ ಕೊಯ್ಲಿನ ಪಯಣ ಇಲ್ಲಿಂದ ಆರಂಭ!" }, emptyD: { en: "After harvesting your crop, enter the quantity here. We will calculate your farm productivity automatically.", kn: "ಬೆಳೆ ಕೊಯ್ಲು ಮಾಡಿದ ನಂತರ ಪ್ರಮಾಣವನ್ನು ಇಲ್ಲಿ ನಮೂದಿಸಿ. ನಿಮ್ಮ ಜಮೀನಿನ ಉತ್ಪಾದಕತೆಯನ್ನು ನಾವು ತಾನಾಗಿ ಲೆಕ್ಕ ಮಾಡುತ್ತೇವೆ." },
  aiT: { en: "AI yield prediction", kn: "AI ಇಳುವರಿ ಮುನ್ಸೂಚನೆ" }, aiN: { en: "AI yield prediction is not available yet. You can still record and compare your harvests.", kn: "AI ಇಳುವರಿ ಮುನ್ಸೂಚನೆ ಇನ್ನೂ ಲಭ್ಯವಿಲ್ಲ. ಆದರೂ ನಿಮ್ಮ ಕೊಯ್ಲನ್ನು ದಾಖಲಿಸಿ ಹೋಲಿಸಬಹುದು." },
  aiMore: { en: "More recorded harvests make future estimates possible. A prediction appears here only after a model has been validated.", kn: "ಹೆಚ್ಚು ಕೊಯ್ಲು ದಾಖಲೆಗಳಿದ್ದರೆ ಮುಂದೆ ಅಂದಾಜು ಸಾಧ್ಯ. ಮಾದರಿ ಪರಿಶೀಲನೆಯಾದ ನಂತರವೇ ಇಲ್ಲಿ ಮುನ್ಸೂಚನೆ ಕಾಣಿಸುತ್ತದೆ." },
  baseT: { en: "Your previous harvest average", kn: "ನಿಮ್ಮ ಹಿಂದಿನ ಕೊಯ್ಲಿನ ಸರಾಸರಿ" }, notForecast: { en: "not a forecast", kn: "ಮುನ್ಸೂಚನೆ ಅಲ್ಲ" }, baseNeed: { en: "Record at least 2 harvests of this crop to see your average.", kn: "ಸರಾಸರಿ ನೋಡಲು ಈ ಬೆಳೆಯ ಕನಿಷ್ಠ 2 ಕೊಯ್ಲು ದಾಖಲಿಸಿ." },
  baseNote: { en: "The average of your own recorded harvests. It ignores this season's weather and crop condition.", kn: "ನಿಮ್ಮದೇ ದಾಖಲಿತ ಕೊಯ್ಲಿನ ಸರಾಸರಿ. ಈ ಋತುವಿನ ಹವಾಮಾನ ಮತ್ತು ಬೆಳೆಯ ಸ್ಥಿತಿಯನ್ನು ಪರಿಗಣಿಸುವುದಿಲ್ಲ." }, range: { en: "Lowest to highest", kn: "ಕನಿಷ್ಠದಿಂದ ಗರಿಷ್ಠ" }, from: { en: "harvests", kn: "ಕೊಯ್ಲುಗಳು" },
  insT: { en: "Insights about your harvest", kn: "ನಿಮ್ಮ ಕೊಯ್ಲಿನ ಬಗ್ಗೆ ಒಳನೋಟಗಳು" },
  chartsT: { en: "How your harvest is changing", kn: "ನಿಮ್ಮ ಕೊಯ್ಲು ಹೇಗೆ ಬದಲಾಗುತ್ತಿದೆ" }, basis: { en: "Show productivity", kn: "ಉತ್ಪಾದಕತೆ ತೋರಿಸಿ" }, actual: { en: "Recorded values only. No estimates.", kn: "ದಾಖಲಿತ ಮೌಲ್ಯಗಳು ಮಾತ್ರ. ಅಂದಾಜು ಇಲ್ಲ." },
  chTime: { en: "Harvest history", kn: "ಕೊಯ್ಲು ಇತಿಹಾಸ" }, chSeason: { en: "By season", kn: "ಋತುವಾರು" }, chCrop: { en: "By crop", kn: "ಬೆಳೆವಾರು" }, chFarm: { en: "By farm", kn: "ಜಮೀನುವಾರು" },
  needTwo: { en: "Record harvests from at least two different options to compare.", kn: "ಹೋಲಿಸಲು ಕನಿಷ್ಠ ಎರಡು ಬೇರೆ ಆಯ್ಕೆಗಳ ಕೊಯ್ಲು ದಾಖಲಿಸಿ." }, needTwoTime: { en: "Two or more harvests are needed to draw a trend.", kn: "ಪ್ರವೃತ್ತಿ ಬರೆಯಲು ಎರಡು ಅಥವಾ ಹೆಚ್ಚು ಕೊಯ್ಲು ಬೇಕು." }, onlyOne: { en: "Only this is recorded so far", kn: "ಇದುವರೆಗೆ ಇದು ಮಾತ್ರ ದಾಖಲಾಗಿದೆ" },
  histT: { en: "Your harvest history", kn: "ನಿಮ್ಮ ಕೊಯ್ಲು ಇತಿಹಾಸ" }, all: { en: "All", kn: "ಎಲ್ಲಾ" }, allFarms: { en: "All farms", kn: "ಎಲ್ಲಾ ಜಮೀನುಗಳು" }, year: { en: "Year", kn: "ವರ್ಷ" }, csv: { en: "Download CSV", kn: "CSV ಡೌನ್‌ಲೋಡ್" }, edit: { en: "Edit", kn: "ತಿದ್ದಿ" }, del: { en: "Delete", kn: "ಅಳಿಸಿ" },
  nofilter: { en: "No harvests match these filters.", kn: "ಈ ಫಿಲ್ಟರ್‌ಗಳಿಗೆ ಹೊಂದುವ ಕೊಯ್ಲು ಇಲ್ಲ." }, area: { en: "Area", kn: "ವಿಸ್ತೀರ್ಣ" }, notes: { en: "Notes", kn: "ಟಿಪ್ಪಣಿ" }, entered: { en: "Values you entered, not verified measurements.", kn: "ನೀವು ನಮೂದಿಸಿದ ಮೌಲ್ಯಗಳು; ಪರಿಶೀಲಿತ ಅಳತೆಗಳಲ್ಲ." },
  dup: { en: "This harvest is already recorded (same farm, crop, season, date and quantity).", kn: "ಈ ಕೊಯ್ಲು ಈಗಾಗಲೇ ದಾಖಲಾಗಿದೆ (ಅದೇ ಜಮೀನು, ಬೆಳೆ, ಋತು, ದಿನಾಂಕ ಮತ್ತು ಪ್ರಮಾಣ)." },
  kharif: { en: "Kharif", kn: "ಖರೀಫ್" }, rabi: { en: "Rabi", kn: "ರಬಿ" }, zaid: { en: "Zaid", kn: "ಜೈದ್" }, other: { en: "Other", kn: "ಇತರೆ" },
} as const;
export type YKey = keyof typeof S;
export function useY() { const { lang } = useT(); return { lang, y: (k: YKey) => S[k][lang] ?? S[k].en }; }

/** Insight sentences from the server's rule codes. Only codes the server returned are rendered; nothing is invented here. */
export function insightText(i: Record<string, unknown>, lang: "en" | "kn", crop: (c: string) => string): string {
  const c = typeof i.crop === "string" ? crop(i.crop) : "";
  const pct = i.pct as number; const diffSeason = i.different_season as boolean; const diffFarm = i.different_farm as boolean;
  const caveat = lang === "kn"
    ? (diffSeason ? " (ಇವು ಬೇರೆ ಋತುಗಳು; ಎಚ್ಚರಿಕೆಯಿಂದ ಹೋಲಿಸಿ.)" : "") + (diffFarm ? " (ಬೇರೆ ಜಮೀನುಗಳು.)" : "")
    : (diffSeason ? " (These are different seasons, so compare with care.)" : "") + (diffFarm ? " (Different farms.)" : "");
  switch (i.code) {
    case "higher": return (lang === "kn" ? `ನಿಮ್ಮ ${c} ಉತ್ಪಾದಕತೆ ಹಿಂದಿನ ದಾಖಲಿತ ಕೊಯ್ಲಿಗಿಂತ ಸುಮಾರು ${pct}% ಹೆಚ್ಚು.` : `Your ${c} productivity was about ${pct}% higher than your previous recorded harvest.`) + caveat;
    case "lower": return (lang === "kn" ? `ನಿಮ್ಮ ${c} ಉತ್ಪಾದಕತೆ ಹಿಂದಿನ ದಾಖಲಿತ ಕೊಯ್ಲಿಗಿಂತ ಸುಮಾರು ${pct}% ಕಡಿಮೆ.` : `Your ${c} productivity was about ${pct}% lower than your previous recorded harvest.`) + caveat;
    case "similar": return (lang === "kn" ? `ನಿಮ್ಮ ${c} ಉತ್ಪಾದಕತೆ ಹಿಂದಿನ ದಾಖಲಿತ ಕೊಯ್ಲಿನಂತೆಯೇ ಇದೆ (5% ಒಳಗೆ).` : `Your ${c} productivity is similar to your previous recorded harvest (within 5%).`) + caveat;
    case "rising3": return lang === "kn" ? `${c}: ಕೊನೆಯ ಮೂರು ಕೊಯ್ಲುಗಳಲ್ಲಿ ಪ್ರತಿ ಬಾರಿಯೂ ಉತ್ಪಾದಕತೆ ಹೆಚ್ಚಿದೆ.` : `${c}: productivity rose each time across your last three harvests.`;
    case "falling3": return lang === "kn" ? `${c}: ಕೊನೆಯ ಮೂರು ಕೊಯ್ಲುಗಳಲ್ಲಿ ಪ್ರತಿ ಬಾರಿಯೂ ಉತ್ಪಾದಕತೆ ಕಡಿಮೆಯಾಗಿದೆ.` : `${c}: productivity fell each time across your last three harvests.`;
    case "need_more": return lang === "kn" ? "ವಿಶ್ವಾಸಾರ್ಹ ಹೋಲಿಕೆಗೆ ಒಂದೇ ಬೆಳೆಯ ಕನಿಷ್ಠ ಎರಡು ಕೊಯ್ಲು ಬೇಕು. ಜಮೀನು ಹೇಗೆ ಸುಧಾರಿಸುತ್ತಿದೆ ಎಂದು ತಿಳಿಯಲು ನಿಮ್ಮ ಮುಂದಿನ ಕೊಯ್ಲನ್ನು ದಾಖಲಿಸಿ." : "You have not recorded enough harvests of the same crop for a reliable comparison. Record your next harvest to understand how your farm is improving.";
    case "limits": return lang === "kn" ? "ಹವಾಮಾನ, ತಳಿ ಮತ್ತು ನಿರ್ವಹಣೆ ವರ್ಷದಿಂದ ವರ್ಷಕ್ಕೆ ಬದಲಾಗುತ್ತವೆ; ಈ ಹೋಲಿಕೆಗಳು ಅವನ್ನು ಪರಿಗಣಿಸುವುದಿಲ್ಲ." : "Weather, variety and management change from year to year; these comparisons do not account for them.";
    default: return "";
  }
}

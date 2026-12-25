// Telefon oder Rechner: eigene Ansicht fürs Telefon. Mit Maus (feiner Zeiger) erst bis 600 Pixel Breite, damit ein
// schmales Fenster oder eine vergrößerte Seite am Rechner die Rechneransicht behält; mit dem Finger (grober Zeiger)
// wie bisher bis 760 Pixel, und flach im Querformat.
const ANFRAGE = "(max-width: 600px), (pointer: coarse) and (max-width: 760px), (pointer: coarse) and (max-height: 500px)";
// Ein Telefon quer: breit und flach. Das Verhältnis hält die Tastatur heraus, die ein hochkant gehaltenes Telefon flach macht.
const QUER = "(max-height: 500px) and (min-aspect-ratio: 5/4)";
export const geraet = $state({ mobil: false, quer: false });

export function geraetStarten(): void {
  const mobil = matchMedia(ANFRAGE), quer = matchMedia(QUER);
  const lesen = () => { geraet.mobil = mobil.matches; geraet.quer = mobil.matches && quer.matches; };
  lesen();
  for (const m of [mobil, quer]) m.addEventListener("change", lesen);
}

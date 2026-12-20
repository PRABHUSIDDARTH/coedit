import { Lora, Playfair_Display, Source_Serif_4, Space_Grotesk } from "next/font/google";

// The slide themes' fonts (lib/slide-themes.ts), all SIL Open Font License. next/font downloads them at
// build time and serves them from this app, so nothing goes to Google at runtime. Inter and Sora come
// from the app layout. Imported only by the slides editor and the new-deck dialog, so other pages
// don't load them.
const lora = Lora({ variable: "--font-lora", subsets: ["latin"], display: "swap" });
const playfair = Playfair_Display({ variable: "--font-playfair", subsets: ["latin"], display: "swap" });
const sourceSerif = Source_Serif_4({ variable: "--font-source-serif", subsets: ["latin"], display: "swap" });
const spaceGrotesk = Space_Grotesk({ variable: "--font-space-grotesk", subsets: ["latin"], display: "swap" });

/** Class names that define the CSS variables slide-themes.ts refers to. */
export const slideFontsClass = [lora.variable, playfair.variable, sourceSerif.variable, spaceGrotesk.variable].join(" ");

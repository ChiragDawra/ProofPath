import type { Metadata, Viewport } from "next";
import { IBM_Plex_Mono, IBM_Plex_Sans } from "next/font/google";
import { Stalled } from "@/components/stalled";
import { JourneyProvider } from "@/lib/journey";
import "./globals.css";

const sans = IBM_Plex_Sans({ variable: "--sans", subsets: ["latin"] });
const mono = IBM_Plex_Mono({ variable: "--mono", subsets: ["latin"], weight: ["400", "500"] });

export const metadata: Metadata = {
  title: { default: "ProofPath", template: "%s | ProofPath" },
  description:
    "Checks which skills your public GitHub code can prove, and plans only what is missing for the job you want.",
};

export const viewport: Viewport = { themeColor: "#FFFFFF" };

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className={`${sans.variable} ${mono.variable}`}>
      <body>
        <JourneyProvider>{children}</JourneyProvider>
        <Stalled />
      </body>
    </html>
  );
}

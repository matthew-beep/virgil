import type { Metadata } from "next";
import { Geist, JetBrains_Mono, Newsreader } from "next/font/google";
import "./globals.css";
import Providers from "./providers";
import Sidebar from "./Sidebar";
import { themeScript } from "./themes";

// next/font self-hosts these, so no runtime CDN request. tokens/fonts.css reads the variables.
const newsreader = Newsreader({ subsets: ["latin"], axes: ["opsz"], variable: "--font-newsreader" });
const geist = Geist({ subsets: ["latin"], variable: "--font-geist" });
const jetbrains = JetBrains_Mono({ subsets: ["latin"], variable: "--font-jetbrains" });

export const metadata: Metadata = {
  title: "Virgil",
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    // suppressHydrationWarning: themeScript sets inline styles on <html> before
    // React hydrates; keep them rather than treating them as a mismatch.
    <html lang="en" className={`${newsreader.variable} ${geist.variable} ${jetbrains.variable}`} suppressHydrationWarning>
      <head>
        <script dangerouslySetInnerHTML={{ __html: themeScript }} />
      </head>
      <body>
        <Providers>
          {/* Here, not in each route, so the sidebar stays mounted and its key can slide
              from Home to a conversation. */}
          <main>
            <Sidebar />
            {children}
          </main>
        </Providers>
      </body>
    </html>
  );
}

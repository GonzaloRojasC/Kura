import type { Metadata, Viewport } from "next";
import { Geist, Geist_Mono, Silkscreen } from "next/font/google";
import "./globals.css";

const geistSans = Geist({
  variable: "--font-geist-sans",
  subsets: ["latin"],
});

const geistMono = Geist_Mono({
  variable: "--font-geist-mono",
  subsets: ["latin"],
});

/** Pixel type for the logo, view titles, big numbers and small labels only. */
const silkscreen = Silkscreen({
  variable: "--font-pixel",
  subsets: ["latin"],
  weight: ["400", "700"],
});

export const metadata: Metadata = {
  title: "Kura",
  description: "Tu biblioteca personal de enlaces compartidos.",
};

/** Draw behind the phone's status and navigation bars; the layout pads by the safe areas. */
export const viewport: Viewport = {
  viewportFit: "cover",
  themeColor: "#0a0a0a",
  colorScheme: "dark",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="es" className={`${geistSans.variable} ${geistMono.variable} ${silkscreen.variable} h-full antialiased`}>
      <body className="min-h-full">{children}</body>
    </html>
  );
}

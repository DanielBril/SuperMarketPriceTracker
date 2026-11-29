import type { Metadata, Viewport } from "next";
import { Heebo } from "next/font/google";
import "./globals.css";
import { Navigation } from "@/components/Navigation";
import { PinGateModal } from "@/components/PinGateModal";

const heebo = Heebo({
  subsets: ["hebrew", "latin"],
  weight: ["400", "500", "600", "700", "800"],
  variable: "--font-heebo",
  display: "swap",
});

export const metadata: Metadata = {
  title: "סופר-חכם — השוואת מחירי סופרמרקטים ותכנון קניות למשפחה",
  description:
    "השוואת מחירים מהירה בסופרמרקטים בישראל לפי חוק שקיפות המחירים, מבצעים חמים ופיצול סל קניות חכם.",
  manifest: "/manifest.json",
  icons: {
    icon: "/icons/icon-192.png",
    apple: "/icons/icon-192.png",
  },
  appleWebApp: {
    capable: true,
    statusBarStyle: "default",
    title: "סופר-חכם",
  },
};

export const viewport: Viewport = {
  themeColor: "#15803D",
  width: "device-width",
  initialScale: 1,
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="he" dir="rtl" className={heebo.variable}>
      <body className="font-sans antialiased bg-[#F8FAFC] text-slate-900 min-h-screen flex flex-col">
        <Navigation />
        <PinGateModal />
        <main className="flex-1 w-full max-w-6xl mx-auto px-3 sm:px-6 pt-4 pb-28 md:pb-12">
          {children}
        </main>
      </body>
    </html>
  );
}

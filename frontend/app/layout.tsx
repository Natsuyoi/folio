import "./globals.css";
import "./showcase.css";
import "./v15.css";
import type { Metadata } from "next";
export const metadata: Metadata = {
  title: "Folio · 知识工作台",
  description: "私有知识库、可追溯的回答与工具记录",
};
export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="zh-CN">
      <body>{children}</body>
    </html>
  );
}

export default {
  output: process.env.NEXT_PUBLIC_DEMO === "true" ? "export" : "standalone",
  trailingSlash: process.env.NEXT_PUBLIC_DEMO === "true",
  poweredByHeader: false,
  devIndicators: false,
  async rewrites() {
    if (process.env.NEXT_PUBLIC_DEMO === "true") return [];
    // Direct local startup; in Compose Nginx routes /api before reaching Next.
    const origin = process.env.LOCAL_API_ORIGIN || "http://127.0.0.1:8000";
    return [{ source: "/api/:path*", destination: origin + "/api/:path*" }];
  },
};

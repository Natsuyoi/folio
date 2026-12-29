export default {
  output: "standalone",
  poweredByHeader: false,
  devIndicators: false,
  async rewrites() {
    // Direct local startup; in Compose Nginx routes /api before reaching Next.
    const origin = process.env.LOCAL_API_ORIGIN || "http://127.0.0.1:8000";
    return [{ source: "/api/:path*", destination: origin + "/api/:path*" }];
  },
};

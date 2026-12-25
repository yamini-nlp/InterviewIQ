const backendUrl = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

const nextConfig = {
  output: "standalone",
  experimental: {
    proxyTimeout: 120000,
  },
  env: {
    NEXT_PUBLIC_API_URL: backendUrl,
  },
  webpack: (config, { isServer }) => {
    if (!isServer) {
      config.resolve.fallback = {
        ...config.resolve.fallback,
        fs: false,
        path: false,
        encoding: false,
      };
    }
    return config;
  },
  async rewrites() {
    const proxied = [
      "questions",
      "evaluate",
      "simulate",
      "reports",
      "mlim",
      "integrity",
      "sessions",
      "privacy",
    ];
    return [
      ...proxied.map((segment) => ({
        source: `/api/proxy/api/${segment}/:path*`,
        destination: `${backendUrl}/api/${segment}/:path*`,
      })),
      {
        source: "/api/proxy/api/auth/logout-all",
        destination: `${backendUrl}/api/auth/logout-all`,
      },
    ];
  },
};

module.exports = nextConfig;

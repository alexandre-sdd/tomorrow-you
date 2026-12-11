/** @type {import('next').NextConfig} */
const backendApiUrl = (
  process.env.BACKEND_API_URL
  || process.env.NEXT_PUBLIC_API_BASE_URL
  || "http://localhost:8000"
).replace(/\/+$/, "");

const nextConfig = {
  reactStrictMode: true,
  experimental: {
    // Branching can wait for transcript analysis before generating future selves.
    proxyTimeout: 135_000,
  },
  async rewrites() {
    return [
      {
        source: "/recruiter-api/:path*",
        destination: `${backendApiUrl}/_recruiter/:path*`,
      },
      {
        source: "/api/:path*",
        destination: `${backendApiUrl}/:path*`,
      },
    ];
  },
};

export default nextConfig;

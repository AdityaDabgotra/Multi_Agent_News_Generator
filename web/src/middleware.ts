export { default } from "next-auth/middleware";

// Everything below needs a signed-in person; the landing page and /login stay public.
export const config = {
  matcher: ["/studio/:path*", "/factcheck/:path*", "/api/backend/:path*"],
};

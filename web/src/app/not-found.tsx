import Link from "next/link";

export default function NotFound() {
  return (
    <div className="grid min-h-screen place-items-center px-4 text-center">
      <div>
        <p className="text-sm font-bold text-brand-600">404</p>
        <h1 className="mt-2 text-3xl font-extrabold text-ink-900 dark:text-white">Page not found</h1>
        <Link href="/" className="btn-primary mt-6">Back to Meridian</Link>
      </div>
    </div>
  );
}
